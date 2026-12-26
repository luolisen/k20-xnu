#define main bus_regression
#include "loader-bus.c"
#undef main
static uint32_t p1_be32(const uint8_t *p){
    return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];
}
#include "p1-store.inc"
static void be(uint8_t *p,uint32_t n){p[0]=n>>24;p[1]=n>>16;p[2]=n>>8;p[3]=n;}
static void vh(uint8_t *p,uint32_t n){be(p,0x48580005);be(p+4,0x80002100);be(p+40,4096);be(p+44,n);}
static int corrupt(uint64_t lba,uint32_t n,void *buf){
    if(!p1_shadow_read(lba,n,buf))return 0;
    ((uint8_t *)buf)[2]^=1;return 1;
}
int main(void){
    uint8_t *m=mmap(NULL,P1_BUS_LAB_SIZE,PROT_READ|PROT_WRITE,MAP_ANON|MAP_PRIVATE,-1,0);
    assert(m!=MAP_FAILED);
    uintptr_t a=(uintptr_t)m;
    struct p1_shadow_header *h=(void *)m;
    uint64_t size=503224184832ULL/4096, n=p1_store_length(size);
    assert(n==120755968 && p1_store_length(0)==0 && p1_store_length(UINT64_MAX)==0);
    memcpy(h->magic,"K20SHD01",8);h->version=1;h->used=2;h->sectors=n;
    h->lba[0]=0;h->lba[1]=n-1;
    vh(m+P1_SPARSE_SKIP+1024,n);vh(m+P1_SPARSE_SKIP+4096+3072,n);
    block_shared.parts=5;
    assert(!p1_shadow_open(a+8,size) && !p1_shadow_open(a,size+256));
    h->lba[1]=0;assert(!p1_shadow_open(a,size));
    h->lba[1]=n;assert(!p1_shadow_open(a,size));
    h->lba[1]=n-1;h->used=P1_SPARSE_LIMIT+1;assert(!p1_shadow_open(a,size));h->used=2;
    h->reserved[0]=1;assert(!p1_shadow_open(a,size));h->reserved[0]=0;
    block_write_requested=1;assert(!p1_shadow_open(a,size));block_write_requested=0;
    m[P1_SPARSE_SKIP+1024]^=1;assert(!p1_shadow_open(a,size));m[P1_SPARSE_SKIP+1024]^=1;
    assert(p1_shadow_open(a,size) && !p1_shadow_open(a,size));
    assert(block_shared.parts==6 && block_shared.part[5].blocks==n);
    for(unsigned op=0;op<6;op++){
        assert(!p1_store_request(0,op,10,1));assert(!p1_store_request(5,op,n-1,2));
        assert(!p1_store_request(5,op,n,1));assert(!p1_store_request(5,op,-1ULL,1));
        assert(!p1_store_request(5,op,n,-1ULL));assert(!p1_store_request(5,op,0,0));
        assert(!p1_store_request(5,op,0,1025));
    }
    assert(!p1_shadow_read(P1_STORE_FIRST-1,1,block_buffer) && !p1_shadow_write(P1_STORE_FIRST+n,1,block_buffer));
    memset(block_buffer,0xdb,sizeof(block_buffer));
    assert(p1_store_request(5,0,n-1025,1024));
    for(unsigned i=0;i<BLOCK_BUFFER_SIZE;i++)assert(!block_buffer[i]);
    for(unsigned i=0;i<BLOCK_BUFFER_SIZE;i++)block_buffer[i]=(uint8_t)(i^(i>>12));
    assert(p1_store_request(5,2,n-1025,1024));
    assert(p1_store_request(5,3,0,1) && !p1_store_request(5,3,1,1));
    memset(block_buffer,0,sizeof(block_buffer));assert(p1_store_request(5,0,n-1025,1024));
    for(unsigned i=0;i<BLOCK_BUFFER_SIZE;i++)assert(block_buffer[i]==(uint8_t)(i^(i>>12)));
    assert(p1_store_request(5,1,1,1));
    p1_store.io.read=corrupt;assert(!p1_store_request(5,1,1,1));p1_store.io.read=p1_shadow_read;
    assert(p1_store.checked==p1_store.bytes && p1_store.writes==2 && p1_store.flushes==1);
    assert(p1_store_headers(&p1_store.io,1));
    h->used=P1_SPARSE_LIMIT;assert(!p1_store_request(5,1,3,1));
    assert(!munmap(m,P1_BUS_LAB_SIZE));
    puts("full geometry, end of disk, bad maps, alias, exhausted storage, read-after-write fault PASS");
    return 0;
}
