#include <stdint.h>
#include <stdbool.h>
#include <assert.h>
#include <stdio.h>
#define PAGE_SIZE 16384
#define ELEMENT_SIZE 16
struct dma {uint64_t virt,phys;};
struct channel {struct dma tre_ring,event_ring;bool started,to_ipa,command;uint32_t next,done,slots,id,buffer_size;};
struct tre {uint64_t addr;uint16_t len_opcode,reserved;uint32_t flags;};
struct event {uint64_t xfer;uint16_t len;uint8_t code,type,chid;};
#include "../src/p1-ring.h"
int main(void) {
    struct tre tre[16]={0};
    struct channel ch={.tre_ring={(uintptr_t)tre,0x120000000},.event_ring={2,0x230000000},.next=1,.slots=16,.started=true,.id=4,.buffer_size=16384};
    uint32_t slot=0;
    assert(p1_dma_ring_memory(&ch));
    for(unsigned i=0;i<32;i++) {
        ch.done=UINT32_MAX-15+i;ch.next=ch.done+1;
        struct tre *t=tre+ch.done%16;
        *t=(struct tre){.addr=4096,.len_opcode=16384,.flags=2u<<16};
        struct event e={.xfer=ch.tre_ring.phys+16*(ch.done%16),.len=16384,.code=2,.type=0x22,.chid=4};
        assert(p1_expected_completion(&ch,&e,&slot) && slot==ch.done%16);
        for(unsigned bit=0;bit<64;bit++){
            e.xfer^=1ull<<bit;assert(!p1_expected_completion(&ch,&e,&slot));e.xfer^=1ull<<bit;
        }
        for(unsigned k=0;k<256;k++) {
            e.code=k;assert(p1_expected_completion(&ch,&e,&slot)==(k==1 || k==2));e.code=2;
            e.type=k;assert(p1_expected_completion(&ch,&e,&slot)==(k==0x22));e.type=0x22;
            e.chid=k;assert(p1_expected_completion(&ch,&e,&slot)==(k==4));e.chid=4;
        }
        e.len++;assert(!p1_expected_completion(&ch,&e,&slot));e.len--;
        ch.command=ch.to_ipa=true;
        assert(!p1_expected_completion(&ch,&e,&slot));
        t->flags=3u<<16;t->len_opcode=9;e.len=1;
        for(unsigned k=0;k<256;k++) {
            e.type=k;assert(p1_expected_completion(&ch,&e,&slot)==(k==0x23));
        }
        e.type=0x23;
        for(unsigned k=0;k<256;k++){
            e.len=k;assert(p1_expected_completion(&ch,&e,&slot)==(k==1));
        }
        e.len=1;t->flags=4u<<16;assert(!p1_expected_completion(&ch,&e,&slot));
        t->addr=0;t->len_opcode=0;e.len=0;
        for(unsigned k=0;k<256;k++){
            e.type=k;assert(p1_expected_completion(&ch,&e,&slot)==(k==0x24));
        }
        e.type=0x24;e.len=1;assert(!p1_expected_completion(&ch,&e,&slot));e.len=0;
        t->reserved=1;assert(!p1_expected_completion(&ch,&e,&slot));t->reserved=0;
        for(unsigned k=0;k<256;k++){
            t->flags=k<<16;assert(p1_expected_completion(&ch,&e,&slot)==(k==4));
        }
        t->flags=4u<<16;
        ch.next=ch.done;assert(!p1_expected_completion(&ch,&e,&slot));
        ch.next=ch.done+16;assert(!p1_expected_completion(&ch,&e,&slot));
        ch.command=ch.to_ipa=false;
    }
    assert(p1_ring_index(0xffffff00ULL,16,0xfffffff0ULL,&slot) && slot==15);
    assert(!p1_ring_index(0xffffff00ULL,16,0x1fffffff0ULL,&slot));
    assert(!p1_ring_index((1ull<<36)-128,16,(1ull<<36)-128,&slot));
    assert(!p1_ring_index(4096,0,4096,&slot) && !p1_ring_index(4096,1025,4096,&slot));
    assert(!p1_ring_index(4096,3,4096,&slot) && !p1_ring_index(4096,16,4111,&slot));
    ch.tre_ring.phys=ch.event_ring.phys;assert(!p1_dma_ring_memory(&ch));
    puts("GPI: full TRE address, ring end, sequence wrap, stale/empty events, codes, type, channel, buffer length and disjoint DMA passed");
}
