/* This file is compiled only into a local, single-board boot package.
 * p1_expected_{map,record,args} come from the verified static slot, never
 * from an Android file map. The general BlockIO write path stays disabled. */
#ifdef P1_UEFI_STORE
#ifndef P1_STORE_FIXTURE
#include "p1-store-config.h"
#endif
#ifndef P1_GUARDED_FILE
_Static_assert(sizeof(p1_expected_map)==92 && sizeof(p1_expected_record)==4096,"local binding ABI");
#else
_Static_assert(sizeof(p1_expected_map)>=92 && sizeof(p1_file_head)==8192 && sizeof(p1_file_tail)==8192 &&
    sizeof(p1_cp_a)==4096 && sizeof(p1_cp_b)==4096,"offline file ABI");
#endif
static struct {
    efi_block_io *bio;
    efi_block_media *media;
    uint32_t id;
    uint64_t capacity,sectors,record;
    int enabled;
} p1_target;
static int p1_media_live(void) {
    efi_block_io *b=p1_target.bio;
    efi_block_media *m=p1_target.media;
    return b && m && m==b->media && m->media_id==p1_target.id && m->present &&
        !m->removable && m->logical && !m->read_only && m->block_size==4096 &&
        m->io_align<=8192 && (!m->io_align || !(m->io_align&(m->io_align-1))) &&
        p1_target.capacity && m->last_block==p1_target.capacity-1 &&
        b->read_blocks && b->write_blocks && b->flush_blocks && hc_list_is_uefis();
}
/* A relocated PE image is page aligned. Treat the uint8_t arrays as
 * actual runtime DMA addresses, even if the linker requested 8 KiB. */
static int p1_dma_aligned(uintptr_t address,uint32_t io_align) {
    uint32_t alignment=io_align>4096?io_align:4096;
    return address && !(io_align&(io_align-1)) && alignment<=8192 && !(address&(alignment-1));
}
static int p1_target_range(uint64_t at,uint32_t n,void *buf) {
    if(!p1_target.enabled || !p1_media_live() || !p1_dma_aligned((uintptr_t)buf,p1_target.media->io_align) ||
       !n || n>BLOCK_BUFFER_SIZE/4096 || p1_target.sectors!=p1_store_length(p1_target.capacity) ||
       at<P1_STORE_FIRST || at-P1_STORE_FIRST>=p1_target.sectors)return 0;
    return n<=p1_target.sectors-(at-P1_STORE_FIRST);
}
/* Only the disposable-file build translates the mailbox address. Fixed
 * install packages have no file extent or Android checkpoint in them. */
static int p1_media_position(uint64_t *at,uint32_t n,void *buf) {
    if(!p1_target_range(*at,n,buf))return 0;
#ifdef P1_GUARDED_FILE
    uint64_t first=p1_file_first+2, limit=first+(512ULL<<8);
    if(p1_target.record!=p1_file_first || p1_file_first<p1_main_start ||
       p1_target.sectors!=(512ULL<<8) || limit+2>p1_target.capacity-P1_STORE_TRAILER)return 0;
    *at=first+(*at-P1_STORE_FIRST);
    if(*at<first || *at>=limit || n>limit-*at)return 0;
#endif
    return 1;
}
static int p1_media_read(uint64_t at,uint32_t n,void *buf) {
    if(!p1_media_position(&at,n,buf))return 0;
    efi_block_io *b=p1_target.bio;
    for(uint32_t off=0;off<n;off+=256){
        uint64_t bytes=(uint64_t)(n-off>256?256:n-off)*4096;
        uint8_t *out=(uint8_t *)buf+off*4096;
        flush_dcache((uintptr_t)out,(uintptr_t)out+bytes);
        if(!p1_media_live() || b->read_blocks(b,p1_target.id,at+off,bytes,out)!=0)return 0;
        flush_dcache((uintptr_t)out,(uintptr_t)out+bytes);
    }
    return p1_media_live();
}
static int p1_media_write(uint64_t at,uint32_t n,void *buf) {
    if(!p1_media_position(&at,n,buf) || !p1_store.armed || p1_store.io.tag!=P1_STORE_DEVICE ||
       p1_store.errors || block_write_requested || buf!=block_buffer)return 0;
    efi_block_io *b=p1_target.bio;
    for(uint32_t off=0;off<n;off+=256){
        uint64_t bytes=(uint64_t)(n-off>256?256:n-off)*4096;
        uint8_t *in=(uint8_t *)buf+off*4096;
        clean_dcache((uintptr_t)in,(uintptr_t)in+bytes);
        if(!p1_media_live() || b->write_blocks(b,p1_target.id,at+off,bytes,in)!=0)return 0;
    }
    return p1_media_live();
}
static int p1_media_flush(void) {
    if(!p1_target.enabled || !p1_media_live() || !p1_store.armed || p1_store.io.tag!=P1_STORE_DEVICE || block_write_requested)return 0;
    return p1_target.bio->flush_blocks(p1_target.bio)==0 && p1_media_live();
}
#ifdef P1_GUARDED_FILE
#include "p1-file-bind.inc"
#else
static int p1_media_marked(void) {
    if(!p1_media_live() || p1_target.record+2>P1_STORE_FIRST)return 0;
    uintptr_t dst=(uintptr_t)p1_verify_block;
    flush_dcache(dst,dst+8192);
    if(p1_target.bio->read_blocks(p1_target.bio,p1_target.id,p1_target.record,8192,p1_verify_block)!=0)return 0;
    flush_dcache(dst,dst+8192);
    return !memcmp(p1_verify_block,p1_expected_record,4096) &&
           !memcmp(p1_verify_block+4096,p1_expected_record,4096) && p1_media_live();
}
static int p1_media_bind(const struct p1_map *m,uint32_t length,const char *args) {
    memset(&p1_target,0,sizeof(p1_target));
    if(!args || !str_eq(args,(const char *)p1_expected_args) || !m || length!=sizeof(p1_expected_map) ||
       memcmp(m,p1_expected_map,length) || !p1_map_ok(m,length,0xffffffffULL) || m->count!=1)return 0;
    uint32_t fields[2],crc;
    uint64_t sizes[6];
    memcpy(fields,p1_expected_record+8,sizeof(fields));
    memcpy(sizes,p1_expected_record+16,sizeof(sizes));
    memcpy(&crc,p1_expected_record+4092,4);
    uint64_t capacity=m->end-m->start+1, sectors=p1_store_length(capacity);
    const struct p1_extent *ex=(const struct p1_extent *)(m+1);
    uint64_t rec=(uint64_t)fields[1]*(4ULL<<18);
    if(!sectors || memcmp(p1_expected_record,"K20STO01",8) || fields[0]!=1 || fields[1]>1 ||
       crc!=ufs_crc32(p1_expected_record,4092) || !sizes[0] || sizes[1]!=capacity ||
       sizes[2]!=P1_STORE_FIRST || sizes[3]!=sectors || sizes[4]!=rec+(8ULL<<8) ||
       ex->first!=sizes[4] || ex->blocks!=sizes[5] || !ex->blocks ||
       (uint64_t)ex->first+ex->blocks>rec+(4ULL<<18))return 0;
    efi_block_io *b=p1_cache_partition(m);
    if(!b || !b->media)return 0;
    p1_target.bio=b;p1_target.media=b->media;p1_target.id=b->media->media_id;
    p1_target.capacity=capacity;p1_target.sectors=sectors;p1_target.record=rec;
    if(!p1_media_live())return 0;
    print("P1 store: exact userdata media, slot=%d blocks=%d caching=%d alignment=%d\n",
        (uint64_t)fields[1],sectors,(uint64_t)b->media->write_caching,(uint64_t)b->media->io_align);
    if(!p1_media_marked()){
        print("P1 store: activation absent or invalid, no writes\n");
        return 0;
    }
    return 1;
}
#endif
static int p1_media_publish(void) {
    if(!p1_media_marked() || p1_target.enabled || p1_store.armed){
        print("P1 store: media binding changed before publication\n");return 0;
    }
    uint32_t a=p1_target.media->io_align;
    print("P1 store: firmware alignment=%d data offset=%d verification offset=%d\n",
        (uint64_t)a,(uint64_t)((uintptr_t)block_buffer&8191),(uint64_t)((uintptr_t)p1_verify_block&8191));
    if(!p1_dma_aligned((uintptr_t)block_buffer,a) || !p1_dma_aligned((uintptr_t)p1_verify_block,a)){
        print("P1 store: DMA alignment refused\n");return 0;
    }
    struct p1_io io={p1_target.capacity,P1_STORE_DEVICE,p1_media_read,p1_media_write,p1_media_flush};
    p1_target.enabled=1;
    if(!p1_store_publish(io)){p1_target.enabled=0;print("P1 store: mailbox or HFSX headers refused\n");return 0;}
    return 1;
}
#endif
