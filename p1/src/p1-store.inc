/* A single synthetic block device over a bounded backing store. Absolute
 * LBAs below are relative only to the verified userdata partition. The
 * ordinary test loader can bind only the sparse memory implementation.
 * No request can name a system slot or the reserved partition trailer. */
#define P1_STORE_FIRST (8ULL<<18)            /* 8 GiB / 4096 */
#define P1_STORE_TRAILER (16ULL<<8)          /* 16 MiB / 4096 */
#define P1_STORE_MEMORY 0x53523150u
#ifdef P1_GUARDED_FILE
#ifndef P1_UEFI_STORE
#error "offline file requires the maintenance-only loader"
#endif
#define P1_STORE_DEVICE 0x54463150u
#define P1_STORE_BUS 4
#else
#define P1_STORE_DEVICE 0x46523150u
#define P1_STORE_BUS 3
#endif
#define P1_SPARSE_SKIP (1u<<20)
#define P1_SPARSE_LIMIT (((512u<<20)-P1_SPARSE_SKIP)/4096u)
#define P1_LOOKUP 262144u
struct p1_io {
    uint64_t capacity;
    uint32_t tag;
    int (*read)(uint64_t,uint32_t,void *);
    int (*write)(uint64_t,uint32_t,void *);
    int (*sync)(void);
};
static struct {
    struct p1_io io;
    uint64_t sectors,reads,writes,bytes,flushes,errors,checked;
    uint32_t slot,armed;
} p1_store;
static uint8_t p1_verify_block[65536] __attribute__((aligned(0x1000)));
static uint64_t p1_store_length(uint64_t capacity) {
    if(capacity<P1_STORE_FIRST*2+P1_STORE_TRAILER || capacity>=0x100000000ULL)return 0;
#ifdef P1_GUARDED_FILE
    return 512ULL<<8;
#else
    return (capacity-P1_STORE_FIRST-P1_STORE_TRAILER)&~255ULL;
#endif
}
#include "p1-journal.inc"
#ifndef P1_UEFI_STORE
/* Only the RAM loader can take a point-in-time copy. This copy is never
 * counted as a clean checkpoint or used by the fixed-slot writer. */
static uint8_t *p1_cut_buffer;
static int p1_cut_armed,p1_cut_saved,p1_cut_replay;
#endif
static int p1_store_headers(const struct p1_io *io,int clean) {
    uint64_t sectors=p1_store_length(io->capacity);
    if(!sectors || !io->read)return 0;
    for(int k=0;k<2;k++){
        if(!io->read(P1_STORE_FIRST+(k?sectors-1:0),1,p1_verify_block))return 0;
        uint8_t *h=p1_verify_block+(k?3072:1024);
        uint32_t flags=p1_be32(h+4);
        if(p1_be32(h)!=0x48580005 || p1_be32(h+40)!=4096 || p1_be32(h+44)!=sectors ||
           (!k && ((flags&0xe080)!=0x2000 || (clean && !(flags&0x100)))))return 0;
    }
    return 1;
}
static int p1_store_publish(struct p1_io io) {
    uint32_t i=block_shared.parts;
    uint64_t n=p1_store_length(io.capacity);
    if(!n || !i || i>=BLOCK_MAX_PARTS || block_shared.write_part_plus_one || block_write_requested ||
       p1_store.armed || p1_bus.ram || !io.read || !io.write || !io.sync ||
       (io.tag!=P1_STORE_MEMORY
#ifdef P1_UEFI_STORE
        && io.tag!=P1_STORE_DEVICE
#endif
       ))return 0;
    for(uint32_t k=0;k<i;k++)
        if(!memcmp(block_shared.part[k].name,"p1data",7))return 0;
    if(!p1_store_headers(&io,1)){
#if defined(P1_GUARDED_FILE)
        return 0;
#else
#ifndef P1_UEFI_STORE
        if(!p1_cut_replay || io.tag!=P1_STORE_MEMORY)return 0;
#endif
        if(!p1_store_headers(&io,0) || !p1_journal_state(&io,n))return 0;
#endif
    }
    struct loader_block_part *bp=&block_shared.part[i];
    memset(bp,0,sizeof(*bp));memcpy(bp->name,"p1data",7);
    bp->block_size=4096;bp->blocks=n;bp->unit=0xffff;bp->lun=0xff;bp->reserved=io.tag;
    p1_store.io=io;p1_store.sectors=n;p1_store.slot=i;p1_store.armed=1;
    block_bios[i]=NULL;block_shared.parts=i+1;
    block_shared.write_part_plus_one=i+1;block_shared.write_first=0;block_shared.write_caps=BLOCK_CAN_FAST;
    clean_dcache((uint64_t)(uintptr_t)&block_shared,(uint64_t)(uintptr_t)&block_shared+sizeof(block_shared));
    return 1;
}
static int p1_store_request(uint32_t part,uint32_t op,uint64_t lba,uint64_t count) {
    struct p1_io *io=&p1_store.io;
    if(!p1_store.armed || part!=p1_store.slot || part>=BLOCK_MAX_PARTS || block_bios[part] ||
       part+1!=block_shared.parts || block_shared.write_part_plus_one!=part+1 ||
       block_shared.write_first || block_write_requested || block_shared.part[part].blocks!=p1_store.sectors ||
       block_shared.part[part].reserved!=io->tag || p1_store.sectors!=p1_store_length(io->capacity) ||
       !count || count>BLOCK_BUFFER_SIZE/4096 || lba>=p1_store.sectors || count>p1_store.sectors-lba)return 0;
    uint64_t bytes=count*4096,pa=(uint64_t)(uintptr_t)block_buffer,at=P1_STORE_FIRST+lba;
    if(at<P1_STORE_FIRST || at+count>io->capacity-P1_STORE_TRAILER)return 0;
    if(op==BLOCK_OP_READ){
        if(!io->read(at,(uint32_t)count,block_buffer))return 0;
        clean_dcache(pa,pa+bytes);p1_store.reads++;return 1;
    }
    if(op==BLOCK_OP_FLUSH){
        if(lba || count!=1 || !io->sync())return 0;
        p1_store.flushes++;return 1;
    }
    if(op!=BLOCK_OP_WRITE && op!=BLOCK_OP_WRITE_FAST)return 0;
    flush_dcache(pa,pa+bytes);
    if(!io->write(at,(uint32_t)count,block_buffer))return 0;
    if(op==BLOCK_OP_WRITE && !io->sync())return 0;
    for(uint64_t i=0;i<count;i+=sizeof(p1_verify_block)/4096){
        uint32_t n=(uint32_t)(count-i);
        if(n>sizeof(p1_verify_block)/4096)n=sizeof(p1_verify_block)/4096;
        if(!io->read(at+i,n,p1_verify_block) || memcmp(p1_verify_block,block_buffer+i*4096,n*4096))return 0;
    }
    p1_store.checked+=bytes;p1_store.bytes+=bytes;p1_store.writes++;return 1;
}
#ifndef P1_UEFI_STORE
/* Guest sectors map to packed 4 KiB pages. Missing pages read as zero.
 * Hash slots are loader-private, never sourced from the uploaded image. */
struct p1_shadow_header {
    uint8_t magic[8];
    uint32_t version,used;
    uint64_t sectors;
    uint32_t reserved[2];
    uint32_t lba[P1_SPARSE_LIMIT];
};
_Static_assert(sizeof(struct p1_shadow_header)<=P1_SPARSE_SKIP,"sparse index fits");
static struct p1_shadow_header *p1_shadow;
static uint32_t p1_index[P1_LOOKUP];
static uint32_t p1_find(uint32_t key){
    uint32_t k=(key*2654435761u)&(P1_LOOKUP-1);
    for(uint32_t j=0;j<P1_LOOKUP;j++,k=(k+1)&(P1_LOOKUP-1)){
        if(!p1_index[k] || p1_shadow->lba[p1_index[k]-1]==key)return k;
    }
    return P1_LOOKUP;
}
static int p1_shadow_rw(uint64_t at,uint32_t n,void *buf,int write){
    if(!p1_shadow || at<P1_STORE_FIRST || !n || n>BLOCK_BUFFER_SIZE/4096 ||
       at-P1_STORE_FIRST>=p1_shadow->sectors || n>p1_shadow->sectors-(at-P1_STORE_FIRST) ||
       p1_shadow->used>P1_SPARSE_LIMIT)return 0;
    uint32_t key=(uint32_t)(at-P1_STORE_FIRST);
    if(write && n>P1_SPARSE_LIMIT-p1_shadow->used) {
        uint32_t need=0;
        for(uint32_t i=0;i<n;i++){
            uint32_t k=p1_find(key+i);
            if(k==P1_LOOKUP)return 0;
            need+=!p1_index[k];
        }
        if(need>P1_SPARSE_LIMIT-p1_shadow->used)return 0;
    }
    for(uint32_t i=0;i<n;i++){
        uint32_t k=p1_find(key+i);
        if(k==P1_LOOKUP)return 0;
        uint8_t *b=(uint8_t *)buf+i*4096;
        if(!p1_index[k]){
            if(!write){memset(b,0,4096);continue;}
            if(p1_shadow->used>=P1_SPARSE_LIMIT)return 0;
            p1_shadow->lba[p1_shadow->used]=key+i;
            p1_index[k]=++p1_shadow->used;
        }
        uint8_t *page=(uint8_t *)p1_shadow+P1_SPARSE_SKIP+(p1_index[k]-1)*4096;
        if(write)memcpy(page,b,4096);else memcpy(b,page,4096);
    }
    return 1;
}
static int p1_shadow_read(uint64_t lba,uint32_t count,void *buf){return p1_shadow_rw(lba,count,buf,0);}
static int p1_shadow_write(uint64_t lba,uint32_t count,void *buf){
    if(!p1_shadow_rw(lba,count,buf,1))return 0;
    if(p1_cut_armed && p1_cut_buffer && !p1_cut_saved && p1_store.armed &&
       p1_store.io.tag==P1_STORE_MEMORY && p1_journal_state(&p1_store.io,p1_store.sectors)==2){
        /* Single-threaded mailbox owner, between requests. Preserve the
         * first complete non-empty journal after a manual request. */
        uint64_t n=P1_SPARSE_SKIP+(uint64_t)p1_shadow->used*4096;
        if(n>(512ULL<<20))return 0;
        memcpy(p1_cut_buffer,p1_shadow,n);
        memset(p1_cut_buffer+n,0,(512ULL<<20)-n);
        p1_cut_saved=1;
    }
    return 1;
}
static int p1_shadow_sync(void){__atomic_thread_fence(__ATOMIC_SEQ_CST);return 1;}
static int p1_shadow_open(uint64_t address,uint64_t capacity){
    uint64_t n=p1_store_length(capacity);
    if(!address || (address&4095) || address>~0ULL-(512ULL<<20) || !n || p1_store.armed)return 0;
    struct p1_shadow_header *h=(struct p1_shadow_header *)(uintptr_t)address;
    if(memcmp(h->magic,"K20SHD01",8) || h->version!=1 || !h->used || h->used>P1_SPARSE_LIMIT ||
       h->sectors!=n || h->reserved[0] || h->reserved[1])return 0;
    memset(p1_index,0,sizeof(p1_index));p1_shadow=h;
    for(uint32_t i=0;i<h->used;i++) {
        uint32_t k=p1_find(h->lba[i]);
        if(k==P1_LOOKUP || h->lba[i]>=n || p1_index[k]){p1_shadow=NULL;return 0;}
        p1_index[k]=i+1;
    }
    struct p1_io io={capacity,P1_STORE_MEMORY,p1_shadow_read,p1_shadow_write,p1_shadow_sync};
    return p1_store_publish(io);
}
#endif
