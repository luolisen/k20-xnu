#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdbool.h>
#include <string.h>
#define PAGE_SIZE 16384
#define RECEIVE_BUFFER 16384
#define ELEMENT_SIZE 16
#define GSI_PHYS_DEFAULT 0x1e04000
#include "hakios.raphael-gsi-regs.h"
struct dma {uint64_t virt,phys;};
struct channel {struct dma tre_ring,event_ring;bool started,to_ipa,command;uint32_t next,done,slots,id,ring_id,buffer_size,errors;};
struct tre {uint64_t addr;uint16_t len_opcode,reserved;uint32_t flags;};
struct event {uint64_t xfer;uint16_t len;uint8_t code,type,chid;};
#include "../src/p1-ring.h"
static struct channel hw[4],*channels[]={hw,hw+1,hw+2,hw+3};
static bool prepared,ready;
static unsigned gsi_regs,ipa_regs;
static unsigned call,fault,own,mask[7],release_trace[4],release_count,busy,alias,trip;
static bool good(void){return ++call!=fault;}
#define hakios_tl(...) ((void)0)
static unsigned ml_io_map(unsigned start,unsigned size){
    assert(start==GSI_PHYS_DEFAULT+GSI_FROM && size==GSI_SIZE);return good()?1:0;
}
static bool channel_memory(struct channel *ch) {
    unsigned i=(unsigned)(ch-hw);
    ch->tre_ring=(struct dma){1,0x100004000ull+32768*i};
    ch->event_ring=(struct dma){2,0x100008000ull+32768*i};
    if (alias && i==2) ch->tre_ring.phys=hw[0].event_ring.phys;
    ch->id=i+4;ch->ring_id=i;ch->slots=16;
    return good();
}
static uint32_t channel_state(struct channel *ch){return (own>>ch->ring_id)&1;}
static uint32_t event_ring_state(struct channel *ch){return (own>>(ch->ring_id+4))&1;}
static bool p1_gsi_unused(void){return !busy && good();}
static bool channel_setup(struct channel *ch){
    assert(!channel_state(ch) && !event_ring_state(ch));
    own|=1u<<(ch->ring_id+4);if(!good())return false;
    own|=1u<<ch->ring_id;return good();
}
static bool p1_gsi_release(struct channel *ch){
    unsigned i=ch->ring_id;
    assert(release_count<4 && (!release_count || release_trace[release_count-1]>i));
    release_trace[release_count++]=i;
    if(!good())return false;
    own&=~(0x11u<<i);return true;
}
static uint32_t gsi_rd(uint32_t offset);
static void gsi_wr(uint32_t offset,uint32_t value);
static void gsi_interrupts_off(void){memset(mask,0,sizeof(mask));}
#include "../src/p1-channels.inc"
static uint32_t gsi_rd(uint32_t offset){
    if(offset==ERROR_LOG)return trip && (own&4)?1:0;
    if(offset==CNTXT_GLOB_IRQ_STTS)return 0;
    for(unsigned i=0;i<7;i++)if(offset==p1_ee_regs[i])return mask[i];
    assert(0);
}
static void gsi_wr(uint32_t offset,uint32_t value){
    assert(!own);
    for(unsigned i=0;i<7;i++)if(offset==p1_ee_regs[i]){mask[i]=good()?value:0;return;}
    assert(0);
}
static void reset(void) {
    memset(&p1_ee,0,sizeof(p1_ee));memset(hw,0,sizeof(hw));
    for(unsigned i=0;i<7;i++)mask[i]=i+1;
    call=fault=own=release_count=busy=alias=trip=gsi_regs=ipa_regs=0;
}
int main(void) {
    reset();assert(p1_four_rings() && release_count==4 && !own && !p1_ee.active);
    unsigned count=call;
    assert(!p1_four_rings());
    for(unsigned i=1;i<=count;i++) {
        reset();fault=i;assert(!p1_four_rings());
        if (own) assert(p1_ee.active && p1_ee.owned && !mask[0]);
        if (!p1_ee.active) for(unsigned m=0;m<7;m++)assert(mask[m]==m+1);
        release_count=0;assert(p1_ee_end() && !p1_ee.owned && !own);
    }
    reset();busy=1;assert(!p1_four_rings() && !release_count);
    reset();alias=1;assert(!p1_four_rings() && !release_count);
    reset();trip=1;assert(!p1_four_rings() && release_count==3 && !own);
    printf("EE0: four pairs, %u call failures, partial setup/release, mask retry, alias, busy and latched error passed\n",count);
}
