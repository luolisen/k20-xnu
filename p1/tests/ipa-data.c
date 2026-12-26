#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uintptr_t vm_offset_t;
#ifndef __unused
#define __unused __attribute__((unused))
#endif
#define PAGE_SIZE 16384u
#define NSEC_PER_USEC 1000u
#define hakios_tl printf
static int ipa_lock;
static void lck_mtx_lock(int *l){assert(!*l);*l=1;}
static void lck_mtx_unlock(int *l){assert(*l);*l=0;}
static void delay_for_interval(unsigned a,unsigned b){(void)a;(void)b;}
static bool PE_parse_boot_argn(const char *k,void *p,size_t n){(void)k;(void)p;(void)n;return false;}
static void dma_sync(vm_offset_t v,size_t n){(void)v;(void)n;}
/* DEFINITIONS */
static uint32_t reg[GSI_SIZE/4],ipa[0x400],sram[0x2800/4],original[0x2800/4],backup[0x400];
static unsigned fault,allocated,nstart,ncmd,high,low,evhi,epwrites,eprestore,release_num,gsicalls;
static uint8_t memory[110][PAGE_SIZE];
static struct dma buffers[4][64];
static uint32_t *at(unsigned off){assert(off>=GSI_FROM && off<GSI_FROM+GSI_SIZE && !(off&3));return &reg[(off-GSI_FROM)/4];}
static uint32_t gsi_rd(uint32_t off){return *at(off);}
static void gsi_wr(uint32_t,uint32_t);
static uint32_t ipa_rd(uint32_t off){assert(off<4096 && !(off&3));return ipa[off/4];}
static void ipa_wr(uint32_t off,uint32_t v){
    assert(off<4096 && !(off&3));
    if(off==IPA_FILT_ROUT_HASH_FLUSH){assert(v==0x1111);return;}
    assert(off==0x48 || off>=0x808);
    for(unsigned j=0;j<4;j++)if(!channels[j]->to_ipa)assert(off!=ENDP_INIT_NAT(channels[j]->endpoint));
    if(release_num) {if(fault==50+eprestore++)return;}
    else if(fault==30+epwrites++) {ipa[off/4]=v^1;return;}
    ipa[off/4]=v;
}
static uintptr_t ml_io_map(uintptr_t off,size_t size){
    assert(off==GSI_PHYS_DEFAULT+GSI_FROM && size==GSI_SIZE);return fault==2?0:(uintptr_t)reg;
}
static bool dma_page(struct dma *d){
    assert(allocated<110);
    if(fault==3 && !allocated)return false;
    *d=(struct dma){(uintptr_t)memory[allocated],0x100004000ull+allocated*PAGE_SIZE};
    allocated++;return true;
}
static bool channel_memory(struct channel *ch){
    unsigned k=ch->ring_id;
    if(fault==4+k)return false;
    ch->pages=buffers[k];ch->page_count=(ch->buffer_size*ch->slots+PAGE_SIZE-1)/PAGE_SIZE;
    if(!dma_page(&ch->tre_ring)||!dma_page(&ch->event_ring))return false;
    for(unsigned i=0;i<ch->page_count;i++)if(!dma_page(ch->pages+i))return false;
    return true;
}
bool p1_ipa_window(uintptr_t *r,uintptr_t *s){*r=(uintptr_t)ipa;*s=(uintptr_t)sram;return fault!=1;}
bool p1_ipa_healthy(void){return !(fault==21 && ncmd>=2);}
/* PIPELINE */
static void submit(void){
    unsigned n=ncmd++;
    assert(n<5);
    const unsigned ops[]={9,7,8,3,4};
    struct tre t=*tre_at(&command,n);
    assert(t.flags==(TRE_TYPE_COMMAND|TRE_IEOT) && t.addr==slot_phys(&command,n) && t.len_opcode==ops[n]);
    const uint64_t *p=(const uint64_t *)slot_virt(&command,n);
    if(fault==70+n)return;
    if(n>0){
        unsigned a=(p[1]>>12)&65535,b=(p[1]>>40)&65535,len=p[1]&4095;
        unsigned offsets[]={0x488,0x588,0x288,0x388};
        assert(a==offsets[n-1] && b==a+0x80 && len==(n<3?120:72) && ((p[1]>>28)&4095)==len);
        assert(!(p[1]>>56) && p[0]==p[2] && p[0]==table.phys+(n<3?16:8));
        const uint64_t *src=(uint64_t *)(table.virt+p[0]-table.phys);
        assert(!*(uint64_t *)table.virt);
        for(unsigned i=0;i<len/8;i++)assert(src[i]==(n>=3&&!i?0x79eull:table.phys));
        memcpy(sram+a/4,src,len);memcpy(sram+b/4,src,len);
    }else{
        assert(p[0]==zero.phys && p[1]==((0x688ull<<12)|0x140));
        memcpy(sram+0x688/4,(void *)zero.virt,0x140);
    }
    struct event *ev=(struct event *)command.event_ring.virt+n;
    *ev=(struct event){.xfer=command.tre_ring.phys+n*16,.code=2,.type=0x23,.len=1,.chid=4};
    if(fault==80+n)ev->xfer^=1ull<<32;
    if(fault==90+n)ev->code=4;
    if(fault==100+n)ev->type=0x28;
    if(fault==120+n)ev->type=0x24;
    if(fault==130+n)ev->type=0x22;
    if(fault==140+n)ev->len=2;
    if(fault==150+n)tre_at(&command,n)->flags=TRE_TYPE_XFER|TRE_IEOT;
    if(fault==160+n)ev->len=0;
    if(fault==20 && n==4)sram[0x508/4]^=1;
    if(fault==22 && n==4)sram[0x680/4]^=1;
    if(fault==23 && n==4)sram[0x688/4]^=1;
    if(fault==24 && n==4)sram[0x300/4]^=1;
    if(fault==25 && n==4)*at(ERROR_LOG)=1;
    if(fault==26 && n==4)*at(CNTXT_GLOB_IRQ_STTS)=1;
    *at(EV_CNTXT(0,4))=(uint32_t)(command.event_ring.phys+16*(n+1));
}
static void gsi_wr(uint32_t off,uint32_t v){
    if(off==CH_CMD||off==EV_CH_CMD){
        bool ev=off==EV_CH_CMD;unsigned k=v&255,op=v>>24;
        uint32_t *r=at(ev?EV_CNTXT(k,0):CH_CNTXT(k,0));
        unsigned state=(*r>>20)&15;
        if(!op){
            assert(!state);
            if(fault==8+gsicalls++)return;
            state=1;
        }else if(op==1){
            assert(!ev && state==1);
            if(fault==16+nstart){nstart++;return;}
            if(fault==112 && nstart==2)return;
            if(fault==113 && nstart==3)return;
            nstart++;state=2;
        }else if(op==2){assert(!ev && state==2);if(fault==19 && k==5)return;state=3;}
        else if(op==9){assert(!ev && state==3);state=1;}
        else{assert(op==10 && state==1);if(!ev)release_num++;state=0;}
        *r=(*r&~0xf00000)|(state<<20);return;
    }
    for(unsigned i=0;i<4;i++){
        struct channel *ch=channels[i];unsigned id=ch->id;
        if(off==EV_CNTXT(i,0)||off==CH_CNTXT(id,0))v|=*at(off)&0xf00000;
        if(off==EV_CNTXT(i,2)||off==EV_CNTXT(i,3))*at(off+8)=v;
        if(off==EV_DOORBELL(i)+4){assert(v==ch->event_ring.phys>>32);evhi|=1u<<i;}
        if(off==EV_DOORBELL(i))assert(evhi&(1u<<i));
        if(off==CH_DOORBELL(id)+4){
            assert(v==ch->tre_ring.phys>>32 && channel_state(ch)==2);high|=1u<<i;
            if(fault==18 && id==5)*at(EV_CNTXT(i,5))^=1;
        }
        if(off==CH_DOORBELL(id)){
            assert(high&(1u<<i));low|=1u<<i;
            if(ch->command)submit();
        }
    }
    *at(off)=v;
}
int main(int argc,char **argv){
    assert(argc==2);fault=atoi(argv[1]);
    *at(GSI_STATUS)=1;*at(P1_GSI_PARAM2)=(12u<<8)|(17u<<3);
    ipa[IPA_SHARED_MEM_SIZE/4]=0x500;
    for(unsigned off=0x280;off<=0x780;off+=0x80){
        if(off>0x680)break;
        sram[off/4]=sram[off/4+1]=0xdeadbeef;
    }
    sram[0x7c8/4]=sram[0x7cc/4]=0xdeadbeef;
    if(fault==27)sram[0x484/4]^=1;
    for(unsigned i=0;i<7;i++)*at(p1_ee_regs[i])=i+9;
    for(unsigned i=0x808/4;i<0x1000/4;i++)ipa[i]=0x1000+i;
    ipa[0x48/4]=5;
    ipa[ENDP_INIT_HDR_METADATA_MASK(10)/4]=~0u;
    if(fault==28)ipa[ENDP_INIT_HDR(10)/4]=~0u;
    memcpy(original,sram,sizeof sram);memcpy(backup,ipa,sizeof ipa);
    if(fault>=110 && fault<114){
        assert(hakios_ipa_data_setup());
        assert(!ready && prepared && nstart==2 && ncmd==5);
        bool ok=raphael_ipa_data_start();
        assert(ok==(fault<=111));
        if(ok){
            assert(high==15 && low==11 && nstart==4);
            if(fault==111){
                uint8_t p[40]={0x45,0,0,40};
                assert(hakios_ipa_transmit(1,p,sizeof p));assert(low==15);
            }
        }
        raphael_ipa_data_stop();raphael_ipa_data_stop();
    }else{
        bool ok=p1_ipa_tables_probe();
        assert(ok==(fault==0));
        assert(!(high&12) && !(low&12));
        if(ok)assert(nstart==2 && ncmd==5 && high==3 && low==3);
        if(fault==19)assert(p1_ee.active && p1_ee.owned && p1_registers.count);
        if(fault>=50 && fault<=68){assert(p1_registers.count);raphael_ipa_data_stop();}
        if(fault!=19 && fault!=21)assert(!memcmp(original,sram,sizeof sram));
    }
    assert(!ready && !prepared && !ipa_lock);
    if(fault!=19){
        assert(!p1_ee.owned && !p1_ee.active && !p1_registers.count);
        assert(!memcmp(ipa,backup,sizeof ipa));
        for(unsigned i=0;i<7;i++)assert(*at(p1_ee_regs[i])==i+9);
    }
    return 0;
}
