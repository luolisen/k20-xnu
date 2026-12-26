"""Compile the real GSI ring and cleanup code, replacing only MMIO and DMA allocation."""
from pathlib import Path
import os,subprocess,tempfile,unittest
DEV=Path(os.environ.get('K20_WORK','/Volumes/ExStorage/k20-xnu-p1'))/'src/raphael/kernel/bsd/dev'
class Gsi(unittest.TestCase):
    def test_probe(self):
        src=(DEV/'hakios.ipa.c').read_text()
        def take(start,end):
            i=src.index(start);return src[i:src.index(end,i)]
        program=r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "hakios.raphael-gsi-regs.h"
typedef uintptr_t vm_offset_t;
#define PAGE_SIZE 16384
#define GSI_PHYS_DEFAULT 0x1e04000ull
#define NSEC_PER_USEC 1000
#define hakios_tl printf
#ifndef __unused
#define __unused __attribute__((unused))
#endif
static uintptr_t gsi_regs,ipa_regs;
static uint32_t regs[GSI_SIZE/4];
static unsigned writes,mode,configured,ev_msb,ch_msb;
static void delay_for_interval(unsigned a,unsigned b){(void)a;(void)b;}
static void dma_sync(vm_offset_t q,size_t n){(void)q;(void)n;}
static vm_offset_t ml_io_map(vm_offset_t addr,size_t n){
    assert(addr==GSI_PHYS_DEFAULT+GSI_FROM && n==GSI_SIZE);return mode==1?0:addr;
}
''' +take('#define GSI_CH_ALLOCATE','/* The IPA\'s endpoint registers')+take('struct dma {','/* One page')+take('struct tre {','static bool\nchannel_memory').replace('extern void hakios_tl(const char *, ...) __printflike(1,2);','')+r'''
static uint8_t tre[PAGE_SIZE],evt[PAGE_SIZE];
static bool channel_memory(struct channel *ch){
    assert(ch==&command);
    ch->event_ring=(struct dma){(uintptr_t)evt,0x200004000ull};
    ch->tre_ring=(struct dma){(uintptr_t)tre,0x100008000ull};
    return mode!=2;
}
static uint32_t *at(uint32_t off){
    assert(!(off&3)&&off>=GSI_FROM&&off<GSI_FROM+GSI_SIZE);return regs+(off-GSI_FROM)/4;
}
static uint32_t gsi_rd(uint32_t off){return *at(off);}
static void gsi_wr(uint32_t off,uint32_t v){
    ++writes;
    if(mode==18&&off==ERROR_LOG)return;
    if(off==CH_CMD||off==EV_CH_CMD){
        bool event=off==EV_CH_CMD;
        assert((v&255)==(event?0:4));
        uint32_t *p=at(event?EV_CNTXT(0,0):CH_CNTXT(4,0));
        unsigned op=v>>24,s=(*p>>20)&15;
        if(!op){
            assert(!s);
            if((mode==3&&event)||(mode==4&&!event))return;
            s=1;
        }else if(op==1){assert(s==1&&!event);if(mode==5)return;s=2;}
        else if(op==2){assert(s==2&&!event);if(mode==11)return;s=3;}
        else if(op==9){assert(s==3&&!event);s=1;}
        else {assert(op==10&&s==1);s=0;}
        *p=(*p&~0xf00000u)|(s<<20);return;
    }
    if(off==EV_CNTXT(0,0)||off==CH_CNTXT(4,0))v|=*at(off)&0xf00000u;
    if(off==EV_DOORBELL(0)+4){assert(v==2);ev_msb++;}
    if(off==CH_DOORBELL(4)+4){assert(v==1);ch_msb++;}
    if(off==EV_DOORBELL(0)){
        assert(ev_msb==1);
        if(!configured++){assert(v==0x40f0);*at(EV_CNTXT(0,4))=0x4000;*at(EV_CNTXT(0,5))=mode==19?3:2;}
    }
    if(off==CH_DOORBELL(4)){
        assert(ch_msb==1&&v==0x8010&&configured);
        struct tre t;memcpy(&t,tre,sizeof t);
        assert(!t.addr&&!t.len_opcode&&t.flags==((4u<<16)|TRE_IEOT));
        struct event e={.xfer=command.tre_ring.phys,.chid=4,.code=2,.type=0x24};
        if(mode==6)return;
        if(mode==20)e.type=0x28;
        if(mode==21)e.xfer+=16;
        if(mode==22)e.xfer++;
        if(mode==23){*at(EV_CNTXT(0,4))=0x4020;return;}
        if(mode==7)e.chid=3;
        if(mode==8)e.code=0x11;
        if(mode==9)e.xfer+=1ull<<32;
        memcpy(evt,&e,sizeof e);
        *at(EV_CNTXT(0,4))=mode==10?0x4011:0x4010;
    }
    *at(off)=v;
}
''' +take('static void\ngsi_error','/* As Linux\'s ipa_endpoint_program')+take('static void\ntre_fill','/* ---- immediate commands')+take('bool p1_gsi_probe(void);','static void\ncommand_event')+r'''
#include "p1-gsi.inc"
int main(int argc,char **argv){
    assert(argc==2);mode=atoi(argv[1]);*at(GSI_STATUS)=1;
    *at(P1_GSI_PARAM2)=(12u<<8)|(14u<<3);
    if(mode==12)*at(CH_CNTXT(1,0))=1u<<20;
    if(mode==13)*at(EV_CNTXT(2,0))=1u<<20;
    if(mode==14)*at(CNTXT_GLOB_IRQ_STTS)=1;
    if(mode==17||mode==18)*at(ERROR_LOG)=0xfffbbbffu;
    if(mode==15)*at(P1_GSI_PARAM2)=0;
    if(mode==16)*at(GSI_STATUS)=0;
    bool ok=p1_gsi_probe();
    assert(ok==(mode==0 || mode==17));
    if(mode==1||mode==2||(mode>=12&&mode<=16))assert(!writes);
    if(mode!=11)assert(!channel_state(&command)&&!event_ring_state(&command));
    assert(!p1_gsi_probe());
}
'''
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/'gsi'
            subprocess.run(['clang','-std=c11','-O1','-Wno-format','-fsanitize=address,undefined','-fno-sanitize-recover=all','-I',DEV,'-x','c','-','-o',out],input=program.encode(),check=True)
            for trial in range(24):
                with self.subTest(trial=trial):
                    subprocess.run([out,str(trial)],check=True,stdout=subprocess.DEVNULL)
if __name__=='__main__':unittest.main()
