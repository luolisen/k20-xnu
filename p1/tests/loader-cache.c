/* Run the exact AArch64 UEFI cache code against a synthetic read-only disk. */
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <assert.h>
#include <zlib.h>
typedef int efi_status;
typedef uint32_t efi_guid;
typedef uintptr_t efi_handle;
typedef struct { uint32_t type;uint64_t start_lba,end_lba;uint8_t type_guid[16],unique_guid[16]; } efi_partition_info;
typedef struct { uint32_t media_id,logical,present,block_size,io_align;uint64_t last_block; } media;
typedef struct efi_block_io efi_block_io;
struct efi_block_io {media *media;efi_status (*read_blocks)(efi_block_io *,uint32_t,uint64_t,uint64_t,void *);};
#define EFI_PARTITION_INFO_GUID 1
#define EFI_BLOCK_IO_GUID 2
#define EFI_ERROR(status) ((status)!=0)
#define ByProtocol 1
#define str_eq(a,b) (!strcmp(a,b))
#define RESIDENT_RD_OFFSET 4096u
#define RESIDENT_RD_RESERVE 4096u
#define READ_SYSREG(x) 1ULL
static void print(const char *msg, ...){(void)msg;}
static uint8_t block_buffer[1<<20] __attribute__((aligned(8192)));
static uint8_t cache[5*4096] __attribute__((aligned(8192)));
static uint8_t disk[1000*4096];
static uintptr_t win_base=(uintptr_t)cache;
static uint64_t win_size=sizeof(cache),resident_rd_size;
static efi_partition_info info={.type=2,.start_lba=100,.end_lba=1099};
static media m={1,1,1,4096,4096,999};
static int failure,reads;
static uint64_t handle_count=1;
static const char *name="userdata";
static efi_status read_blocks(efi_block_io *io,uint32_t id,uint64_t lba,uint64_t size,void *out){
    assert(io->media==&m && id==1 && lba>0 && size && size%4096==0 && size<=sizeof(block_buffer));
    assert(lba+size/4096<=1000);reads++;
    if(failure==reads)return 1;
    memcpy(out,disk+4096*lba,size);return 0;
}
static efi_block_io bio={&m,read_blocks};
static void ufs_name(efi_partition_info *i,char *out,size_t n){assert(i==&info);snprintf(out,n,"%s",name);}
static int locate(int arg,const efi_guid *g,void *p,uint64_t *n,efi_handle **h){
    static efi_handle handles[]={1,2};
    assert(arg==ByProtocol && !p && *g==1);*n=handle_count;*h=handles;return 0;
}
static int protocol(efi_handle handle,const efi_guid *g,void **out){
    assert(handle==1||handle==2);
    *out=*g==1?(void *)&info:(void *)&bio;return 0;
}
static void release(void *p){assert(p);}
static struct {__typeof__(&locate) locate_handle_buffer;__typeof__(&protocol) handle_protocol;__typeof__(&release) free_pool;} services={locate,protocol,release};
#define BS (&services)
static void wdt_pet(void){}
static uint32_t ufs_crc32(const uint8_t *p,uint32_t n){return (uint32_t)crc32(0,p,n);}
#include "p1-ufs-cache.inc"
#include "p1-lab-data.inc"
static void seal(uint8_t *d){uint32_t c=ufs_crc32(d,96);memcpy(d+96,&c,4);}
static void be32(uint8_t *p,uint32_t n){p[0]=n>>24;p[1]=n>>16;p[2]=n>>8;p[3]=n;}
static void lab_tests(struct p1_map *map){
    _Alignas(8) uint8_t lab[132];
    memcpy(lab,map,100);memset(lab+100,'a',32);
    struct p1_map *b=(void *)lab;
    struct p1_extent *e=(void *)(b+1);
    assert(!p1_separate(map,b));
    e[0].first=80;e[1].first=200;
    assert(p1_separate(map,b));
    b->unique[0]^=1;assert(!p1_separate(map,b));b->unique[0]^=1;
    b->end^=1;assert(!p1_separate(map,b));b->end^=1;
    e[1].first=6;assert(!p1_separate(map,b));e[1].first=200;
    seal(lab);p1_return_data=NULL;
    assert(!p1_load_lab(map,b,132,win_base,RESIDENT_RD_RESERVE+P1_LAB_BYTES,0));
    assert(!p1_load_lab(map,b,0,win_base,0,0));
    assert(!p1_load_lab(map,b,132,win_base,RESIDENT_RD_RESERVE+P1_LAB_BYTES-1,0));
    assert(!p1_return_data&&!p1_return_key[0]);
    uint8_t *h=calloc(1,P1_LAB_BYTES);assert(h);
    uint8_t *a=h+1024,*z=h+P1_LAB_BYTES-1024;
    be32(a,0x48580005);be32(a+4,0x80002100);be32(a+40,4096);be32(a+44,P1_LAB_BYTES/4096);
    memcpy(z,a,512);assert(p1_lab_header(h,P1_LAB_BYTES));
    for (int k=0;k<4;k++){
        uint32_t flags[]={0x4000,0x100,0x2000,0x8000};
        be32(a+4,0x80002100^flags[k]);assert(!p1_lab_header(h,P1_LAB_BYTES));
    }
    be32(a+4,0x80002100);z[3]^=1;assert(!p1_lab_header(h,P1_LAB_BYTES));
    assert(!p1_lab_header(h,P1_LAB_BYTES-1));
    assert(p1_lab_crc(h,8192)==ufs_crc32(h,8192));free(h);
    puts("HFSX independent ranges, media identity, reservation, dual headers, journal and CRC rejection PASS");
}
int main(void){
    _Alignas(8) uint8_t orig[100],bad[100];uint8_t image[12288];
    assert(fread(orig,1,sizeof(orig),stdin)==sizeof(orig) && fread(image,1,sizeof(image),stdin)==sizeof(image));
    assert(getchar()==EOF);lab_tests((struct p1_map *)(void *)orig);
    memset(info.type_guid,'a',16);memset(info.unique_guid,'b',16);
    memcpy(disk+25*4096,image,4096);memcpy(disk+7*4096,image+4096,8192);
    struct p1_map *map=(void *)orig,*b=(void *)bad;
    struct p1_extent *e=(void *)(b+1);
    assert(p1_load_cache(map,sizeof(orig)) && resident_rd_size==sizeof(image) && reads==2);
    assert(!memcmp(cache+4096,image,sizeof(image)));
    for(unsigned n=0;n<sizeof(orig);n++)assert(!p1_map_ok(map,n,12288));
    for(unsigned i=0;i<sizeof(orig);i++){
        memcpy(bad,orig,100);bad[i]^=1;
        assert(!p1_map_ok(b,100,12288));
    }
    assert(!p1_map_ok(map,100,12287));
    #define REJECT(op) do{memcpy(bad,orig,100);op;seal(bad);assert(!p1_map_ok(b,100,12288));}while(0)
    REJECT(e[0].first=7);REJECT(e[1].first=999);REJECT(e[1].blocks=1);
    REJECT(e[0].blocks=0);REJECT(e[0].first=0);REJECT(e[1].blocks=0xffffffffu);
    REJECT(b->bytes=4097);REJECT(b->bytes=4096);REJECT(b->count=1025);REJECT(b->count=0);
    REJECT(b->end=b->start-1);REJECT(b->reserved=1);REJECT(b->version=2);
    #define MEDIA_REJECT(setup,undo) do{reads=0;setup;assert(!p1_load_cache(map,100)&&!resident_rd_size&&!reads);undo;}while(0)
    MEDIA_REJECT(handle_count=2,handle_count=1);MEDIA_REJECT(handle_count=0,handle_count=1);
    MEDIA_REJECT(m.block_size=512,m.block_size=4096);MEDIA_REJECT(m.present=0,m.present=1);
    MEDIA_REJECT(m.logical=0,m.logical=1);MEDIA_REJECT(m.last_block=1999,m.last_block=999);
    MEDIA_REJECT(name="persist",name="userdata");MEDIA_REJECT(info.type_guid[2]++,info.type_guid[2]--);
    MEDIA_REJECT(info.unique_guid[0]++,info.unique_guid[0]--);MEDIA_REJECT(info.start_lba++,info.start_lba--);
    MEDIA_REJECT(info.end_lba--,info.end_lba++);MEDIA_REJECT(m.io_align=16384,m.io_align=4096);
    reads=0;failure=2;assert(!p1_load_cache(map,100)&&!resident_rd_size&&reads==2);failure=0;
    disk[7*4096+901]^=1;assert(!p1_load_cache(map,100)&&!resident_rd_size);disk[7*4096+901]^=1;
    image[32]=0;memcpy(disk+25*4096,image,4096);map->crc=ufs_crc32(image,sizeof(image));seal(orig);
    assert(!p1_load_cache(map,100)&&!resident_rd_size);
    puts("AArch64 UEFI map, protocol identity, fragmented reads, CRC, APFS and rejection paths PASS");
    return 0;
}
