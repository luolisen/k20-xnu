/* Offline-file variant. The mock never accepts a write outside the body. */
#define main bus_regression
#include "loader-bus.c"
#undef main
#include <zlib.h>
#define P1_UEFI_STORE 1
#define P1_STORE_FIXTURE 1
#define P1_GUARDED_FILE 1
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
static int hc_list_is_uefis(void){return 1;}
static void print(const char *msg,...){(void)msg;}
static uint32_t ufs_crc32(const uint8_t *p,uint32_t n){return (uint32_t)crc32(0,p,n);}
static uint32_t p1_be32(const uint8_t *p){
    return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];
}
static uint32_t p1_copy_crc(uint64_t *out,const uint64_t *in,uint64_t bytes,uint32_t crc){
    memcpy(out,in,bytes);return ~(uint32_t)crc32(~crc,(const void *)in,bytes);
}
static void wdt_pet(void){}
#include "p1-cache-map.h"
#include "p1-store.inc"
static _Alignas(8) uint8_t p1_expected_map[92];
static uint8_t p1_expected_args[]="test=file";
static uint8_t p1_file_head[8192]="K20FILE1",p1_file_tail[8192]="K20TAIL1",p1_cp_a[4096],p1_cp_b[4096];
static uint64_t p1_file_first=370000,p1_main_start=302000,p1_cp_first=512,p1_file_capacity=503224184832ULL/4096;
static uint32_t p1_file_crc;
static efi_block_media disk;
static efi_block_io bio;
static efi_block_io *p1_cache_partition(const struct p1_map *m){(void)m;return &bio;}
#include "p1-store-media.inc"
static uint8_t *data;
static int damage, writes;
static void put32(uint8_t *p,uint32_t v){p[0]=v>>24;p[1]=v>>16;p[2]=v>>8;p[3]=v;}
static void header(uint8_t *p){put32(p,0x48580005);put32(p+4,0x80002100);put32(p+40,4096);put32(p+44,131072);}
static int rd(efi_block_io *b,uint32_t id,uint64_t pos,uint64_t bytes,void *buf){
    assert(b==&bio && id==7 && bytes && bytes<=(1<<20) && !(bytes&4095));
    int n=0;
    if(pos==512||pos==1024) {assert(bytes==4096);memcpy(buf,pos==512?p1_cp_a:p1_cp_b,bytes);n=(int)pos/512;}
    else if(pos==p1_file_first) {assert(bytes==8192);memcpy(buf,p1_file_head,bytes);n=3;}
    else if(pos==p1_file_first+2+131072) {assert(bytes==8192);memcpy(buf,p1_file_tail,bytes);n=4;}
    else {
        assert(pos>=p1_file_first+2 && pos+bytes/4096<=p1_file_first+2+131072);
        memcpy(buf,data+(pos-p1_file_first-2)*4096,bytes);n=5;
    }
    if(damage==n)((uint8_t *)buf)[25]^=1;
    return 0;
}
static int wr(efi_block_io *b,uint32_t id,uint64_t pos,uint64_t bytes,void *buf){
    assert(b==&bio && id==7 && bytes && bytes<=(1<<20) && !(bytes&4095));
    assert(pos>=p1_file_first+2 && pos+bytes/4096<=p1_file_first+2+131072);
    memcpy(data+(pos-p1_file_first-2)*4096,buf,bytes);++writes;return 0;
}
static int flush(efi_block_io *b){assert(b==&bio);return 0;}
int main(void){
    assert(fread(p1_expected_map,1,92,stdin)==92 && getchar()==EOF);
    struct p1_map *m=(void *)p1_expected_map;
    data=mmap(NULL,512u<<20,PROT_READ|PROT_WRITE,MAP_ANON|MAP_PRIVATE,-1,0);
    assert(data!=MAP_FAILED);
    header(data+1024);header(data+(512u<<20)-1024);
    disk=(efi_block_media){7,1,0,1,0,0,4096,4096,p1_file_capacity-1};
    bio=(efi_block_io){&disk,rd,wr,flush};
    p1_file_crc=ufs_crc32(data,512u<<20);block_shared.parts=3;
    assert(!p1_media_bind(m,92,"wrong"));
    for(damage=1;damage<=5;damage++)assert(!p1_media_bind(m,92,"test=file"));
    damage=0;
    uint64_t first=p1_file_first;p1_file_first=302000; /* overlaps synthetic system file */
    assert(!p1_media_bind(m,92,"test=file"));p1_file_first=first;
    assert(p1_media_bind(m,92,"test=file"));
    damage=2;assert(!p1_media_publish() && !writes);damage=0;
    assert(p1_media_publish() && p1_store.io.tag==0x54463150 && p1_store.sectors==131072);
    assert(!p1_store_request(3,1,131071,2) && !p1_store_request(3,1,UINT64_MAX,1));
    assert(!p1_media_write(P1_STORE_FIRST-1,1,block_buffer) && !p1_media_write(P1_STORE_FIRST+131072,1,block_buffer));
    assert(!writes);
    memset(block_buffer,0x6e,sizeof(block_buffer));
    assert(p1_store_request(3,2,131072-1024,1024) && writes==4 && data[(512u<<20)-1]==0x6e);
    assert(p1_store_request(3,1,0,1) && writes==5 && data[0]==0x6e);
    assert(p1_media_marked() && p1_media_flush());
    assert(!munmap(data,512u<<20));
    puts("guarded-file: both checkpoints, both guards, stale content, system overlap and last block PASS");
    return 0;
}
