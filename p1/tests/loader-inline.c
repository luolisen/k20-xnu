#define main bus_regression
#include "loader-bus.c"
#undef main
static uint32_t p1_be32(const uint8_t *p){
    return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];
}
#include "p1-store.inc"
#include <zlib.h>
#include <stdlib.h>
#define P1_LAB_BYTES (512ull<<20)
#define RESIDENT_RD_RESERVE (64ull<<20)
static char p1_return_key[33];
static unsigned pets;
static void wdt_pet(void){pets++;}
#define print(...) ((void)0)
static uint32_t ufs_crc32(const uint8_t *p,uint64_t n){return (uint32_t)crc32(0,p,(unsigned)n);}
#include "p1-inline.inc"
int main(void) {
    uint32_t bytes=P1_SPARSE_SKIP+3*4096,len=bytes+48;
    uint8_t *p=calloc(1,len);
    uint64_t size=503224184832ull/4096;
    uint8_t *dst=mmap(NULL,P1_LAB_BYTES,PROT_READ|PROT_WRITE,MAP_ANON|MAP_PRIVATE,-1,0);
    assert(dst!=MAP_FAILED && p);
    const uint64_t ram=P1_LAB_BYTES+RESIDENT_RD_RESERVE;
    memcpy(p,"K20INL01",8);memcpy(p+8,&bytes,4);
    struct p1_shadow_header *h=(void *)(p+16);
    memcpy(h->magic,"K20SHD01",8);h->version=1;h->sectors=p1_store_length(size);h->used=3;
    h->lba[1]=9;h->lba[2]=(uint32_t)h->sectors-1;
    memset(p+16+bytes,'a',32);p[16+bytes-1]=0x81;
    uint32_t crc=ufs_crc32(p+16,bytes);memcpy(p+12,&crc,4);
    #define TRY(n,d,r,c,s,k) p1_inline_seed(p,n,(uintptr_t)(d),r,c,s,k)
    #define STANDARD TRY(len,dst,ram,size,1,0)
    for(unsigned i=0;i<48;i++) {
        p[i]^=1;assert(!STANDARD);p[i]^=1;
    }
    assert(!TRY(0,dst,ram,size,1,0) && !TRY(len-1,dst,ram,size,1,0));
    assert(!TRY(len,dst,ram-1,size,1,0) && !TRY(len,dst,ram,size+256,1,0));
    assert(!TRY(len,dst+1,ram,size,1,0) && !TRY(len,0,ram,size,1,0));
    assert(!TRY(len,dst,ram,size,2,0) && !TRY(len,dst,ram,size,1,1));
    assert(!TRY(len,(uintptr_t)p&~4095ull,ram,size,1,0));
    h->lba[1]=0;assert(!STANDARD);h->lba[1]=9;
    h->lba[2]--;assert(!STANDARD);h->lba[2]++;
    p[16+bytes]='Z';assert(!STANDARD);p[16+bytes]='a';
    p[1024]=3;assert(!STANDARD);p[1024]=0;
    p[16+bytes-1]^=1;assert(!STANDARD);p[16+bytes-1]^=1;
    assert(!pets && !p1_return_key[0] && !block_shared.write_part_plus_one);
    dst[P1_LAB_BYTES-1]=42;dst[bytes]=42;
    assert(STANDARD && pets>1 && !memcmp(p+16,dst,bytes));
    assert(!dst[P1_LAB_BYTES-1] && !dst[bytes] && strlen(p1_return_key)==32 && !memcmp(p1_return_key,p+16+bytes,32));
    assert(!block_shared.write_part_plus_one && !p1_store.armed);
    free(p);assert(!munmap(dst,P1_LAB_BYTES));
    puts("PASS inline compact HFSX carrier: every header byte, ordering, boundary, CRC, key, overlap, 512 MiB zeroing and no publication");
}
