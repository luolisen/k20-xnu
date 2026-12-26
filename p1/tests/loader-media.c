/* Test the exact production slot binder and physical dispatch using a fake
 * BlockIO protocol. Device data is never opened by this executable. */
#define main bus_regression
#include "loader-bus.c"
#undef main
#include <zlib.h>
#define P1_UEFI_STORE 1
#define P1_STORE_FIXTURE 1
#define str_eq(a,b) (!strcmp(a,b))
typedef struct {
    uint32_t media_id, present,removable,logical,read_only,write_caching,block_size,io_align;
    uint64_t last_block;
} efi_block_media;
typedef struct efi_block_io efi_block_io;
struct efi_block_io {
    efi_block_media *media;
    int (*read_blocks)(efi_block_io *,uint32_t,uint64_t,uint64_t,void *);
    int (*write_blocks)(efi_block_io *,uint32_t,uint64_t,uint64_t,void *);
    int (*flush_blocks)(efi_block_io *);
};
static int hc_ok=1;
static int hc_list_is_uefis(void){return hc_ok;}
static void print(const char *msg,...){(void)msg;}
static uint32_t ufs_crc32(const uint8_t *p,uint32_t n){return (uint32_t)crc32(0,p,n);}
static uint32_t p1_be32(const uint8_t *p){
    return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];
}
#include "p1-cache-map.h"
#include "p1-store.inc"
static _Alignas(8) uint8_t p1_expected_map[92],p1_expected_record[4096];
static uint8_t p1_expected_args[]="test=slot";
static efi_block_media disk;
static efi_block_io bio;
static int found=1;
static efi_block_io *p1_cache_partition(const struct p1_map *m){(void)m;return found?&bio:NULL;}
#include "p1-store-media.inc"
static uint64_t sectors,activation;
static unsigned reads,writes,flushes;
static int fail_read,fail_write,fail_flush,corrupt;
static uint8_t marker[8192],head[4096],tail[4096],content[BLOCK_BUFFER_SIZE];
static void put32(uint8_t *p,uint32_t v){p[0]=v>>24;p[1]=v>>16;p[2]=v>>8;p[3]=v;}
static void header(uint8_t *p){
    put32(p,0x48580005);put32(p+4,0x80002100);put32(p+40,4096);put32(p+44,sectors);
}
static int rd(efi_block_io *b,uint32_t id,uint64_t pos,uint64_t bytes,void *buf){
    assert(b==&bio && id==7 && bytes && bytes<=(1<<20) && !(bytes&4095) && !((uintptr_t)buf&4095));
    ++reads;if(fail_read)return -1;
    if(pos==activation){assert(bytes==8192);memcpy(buf,marker,8192);return 0;}
    assert(pos>=P1_STORE_FIRST && pos+bytes/4096<=P1_STORE_FIRST+sectors);
    if(pos==P1_STORE_FIRST){assert(bytes==4096);memcpy(buf,head,4096);}
    else if(pos==P1_STORE_FIRST+sectors-1){assert(bytes==4096);memcpy(buf,tail,4096);}
    else {
        assert(pos>=P1_STORE_FIRST+1 && pos+bytes/4096<=P1_STORE_FIRST+1+1024);
        memcpy(buf,content+(pos-P1_STORE_FIRST-1)*4096,bytes);
        if(corrupt)((uint8_t *)buf)[0]^=1;
    }
    return 0;
}
static int wr(efi_block_io *b,uint32_t id,uint64_t pos,uint64_t bytes,void *buf){
    assert(b==&bio && id==7 && bytes && bytes<=(1<<20) && !(bytes&4095) && !((uintptr_t)buf&4095));
    assert(pos>=P1_STORE_FIRST+1 && pos+bytes/4096<=P1_STORE_FIRST+1+1024);
    ++writes;if(fail_write)return -1;
    memcpy(content+(pos-P1_STORE_FIRST-1)*4096,buf,bytes);
    return 0;
}
static int flush(efi_block_io *b){assert(b==&bio);++flushes;return fail_flush;}
int main(void){
    assert(fread(p1_expected_map,1,92,stdin)==92);
    assert(fread(p1_expected_record,1,4096,stdin)==4096 && getchar()==EOF);
    struct p1_map *m=(void *)p1_expected_map;
    uint64_t n=m->end-m->start+1;
    sectors=p1_store_length(n);activation=(uint64_t)p1_expected_record[12]*(4ULL<<18);
    disk=(efi_block_media){7,1,0,1,0,0,4096,4096,n-1};
    bio=(efi_block_io){&disk,rd,wr,flush};
    header(head+1024);header(tail+3072);block_shared.parts=7;
    assert(p1_dma_aligned(0x3000,0) && p1_dma_aligned(0x3000,4096) && p1_dma_aligned(0x4000,8192));
    assert(!p1_dma_aligned(0x3000,8192) && !p1_dma_aligned(0x3001,0) && !p1_dma_aligned(0x4000,3));
    assert(!p1_media_publish() && !p1_media_flush());
#define BIND() p1_media_bind(m,92,"test=slot")
    assert(!p1_media_bind(m,92,"test=other") && !p1_media_bind(m,91,"test=slot"));
    found=0;assert(!BIND());found=1;
    assert(!BIND() && !p1_media_publish() && !writes);
    memcpy(marker,p1_expected_record,4096);
    assert(!BIND());memcpy(marker+4096,marker,4096);marker[0]^=1;assert(!BIND());marker[0]^=1;
    assert(!p1_media_write(P1_STORE_FIRST+1,1,block_buffer));
    for(unsigned k=0;k<4096;k+=31) {
        marker[k+4096]^=2;assert(!BIND());marker[k+4096]^=2;
    }
#define INVALID(code,undo) do{code;assert(!BIND() && !p1_target.enabled);undo;}while(0)
    INVALID(disk.removable=1,disk.removable=0);INVALID(disk.read_only=1,disk.read_only=0);
    INVALID(disk.logical=0,disk.logical=1);INVALID(disk.present=0,disk.present=1);
    INVALID(disk.io_align=3,disk.io_align=4096);INVALID(disk.io_align=16384,disk.io_align=4096);
    INVALID(disk.last_block++,disk.last_block--);INVALID(disk.block_size=512,disk.block_size=4096);
    INVALID(bio.write_blocks=NULL,bio.write_blocks=wr);INVALID(bio.flush_blocks=NULL,bio.flush_blocks=flush);
    INVALID(hc_ok=0,hc_ok=1);INVALID(fail_read=1,fail_read=0);
    INVALID(m->crc^=1,m->crc^=1);INVALID(p1_expected_record[100]^=1,p1_expected_record[100]^=1);
    assert(BIND());marker[4096]^=1;assert(!p1_media_publish());marker[4096]^=1;
    tail[3072]^=1;assert(!p1_media_publish());tail[3072]^=1;
    head[1030]^=1;assert(!p1_media_publish());head[1030]^=1;
    assert(!writes && !p1_store.armed && !p1_target.enabled);
    assert(p1_media_publish() && !p1_media_publish() && p1_store.sectors==sectors);
    assert(!p1_media_write(P1_STORE_FIRST-1,1,block_buffer));
    assert(!p1_media_write(P1_STORE_FIRST+sectors,1,block_buffer));
    assert(!p1_media_write(P1_STORE_FIRST+sectors-1,2,block_buffer));
    assert(!p1_media_write(UINT64_MAX,2,block_buffer));
    assert(!p1_media_write(P1_STORE_FIRST+1,1,p1_verify_block));
    assert(!p1_store_request(1,2,1,1) && !p1_store_request(7,2,sectors-1,2));
    disk.media_id++;assert(!p1_media_flush() && !p1_store_request(7,2,1,1));disk.media_id--;
    block_write_requested=1;assert(!p1_media_flush() && !p1_store_request(7,2,1,1));block_write_requested=0;
    assert(!writes && !flushes);
    for(unsigned i=0;i<sizeof(block_buffer);i++)block_buffer[i]=(uint8_t)(i^(i>>11));
    assert(p1_store_request(7,2,1,1024) && writes==4 && !flushes);
    assert(!memcmp(content,block_buffer,sizeof(content)));
    memset(block_buffer,0,sizeof(block_buffer));
    assert(p1_store_request(7,0,1,1024) && !memcmp(content,block_buffer,sizeof(content)));
    assert(p1_store_request(7,1,2,1) && flushes==1);
    assert(p1_store_request(7,3,0,1) && flushes==2);
    fail_write=1;assert(!p1_store_request(7,2,1,1));fail_write=0;
    fail_flush=1;assert(!p1_store_request(7,3,0,1));fail_flush=0;
    corrupt=1;assert(!p1_store_request(7,2,1,1));corrupt=0;
    p1_store.errors=1;assert(!p1_media_write(P1_STORE_FIRST+1,1,block_buffer));
    assert(p1_store.bytes==(4u<<20)+4096 && p1_store.checked==p1_store.bytes && p1_store.writes==2);
    puts("fixed slot: media identity, activation twins, journal, range, DMA, flush and readback faults PASS");
    return 0;
}
