#include <stdint.h>
#include <stdio.h>
#include <assert.h>
#include <string.h>
#define P1_RTC_CORE 0xc440000ULL
#define P1_RTC_CFG 0xc40a000ULL
#define P1_RTC_OBS 0xe600000ULL
#define CNTFRQ_EL0 1
#define CNTVCT_EL0 2
static uint64_t counter;
#define READ_SYSREG(r) ((r)==1?19200000ULL:(counter+=640))
static uint32_t p1_rtc_mmio(uint64_t pa);
static void p1_rtc_issue(uint64_t obs,uint32_t cmd);
#include "p1-pon.inc"
static unsigned fault,scratch,issued,last,hold,reads;
static uint64_t obs=P1_RTC_OBS+0x80*36,wr=0xc600000ULL+0x10000*36;
static uint32_t p1_rtc_mmio(uint64_t pa) {
    if(pa==P1_RTC_CORE)return fault==1?0x40000000:0x50000000;
    if(pa>=P1_RTC_CORE+0x900 && pa<P1_RTC_CORE+0x1100){
        unsigned i=(pa-P1_RTC_CORE-0x900)/4;
        return (i==36 || i==28 || (fault==3 && i==33))?0x800:0;
    }
    if(pa>=P1_RTC_CFG+0x700 && pa<P1_RTC_CFG+0xf00) {
        unsigned i=(pa-P1_RTC_CFG-0x700)/4;
        return (i==28 || fault==2)?1:0;
    }
    if(pa==obs+8 || pa==wr+8)return fault==4?0:(fault==5?9:1);
    if(pa==obs+0x18) {
       if(last==5)return fault==6?5:4;
       assert(last==0x8f);reads++;
       if(fault==7 && reads==2)return scratch^1;
       return scratch;
    }
    assert(0);return 0;
}
static void p1_rtc_issue(uint64_t pa,uint32_t cmd) {
    if(pa==obs){assert(cmd==((1u<<27)|0x50) || cmd==((1u<<27)|0x8f0));last=(cmd&0xff0)>>4;return;}
    if(pa==wr+0x10){hold=cmd;return;}
    assert(pa==wr && cmd==0x8f0 && (hold&1)==(scratch&1));
    issued++;if(fault!=8)scratch=hold;
}
int main(void){
    uint32_t i=0,value=0;
    for(fault=1;fault<=7;fault++){reads=0;assert(!p1_pon_inspect(&i,&value) && !issued);}
    fault=0;
    for(unsigned original=0;original<256;original++) {
        scratch=original;issued=0;
        assert(p1_pon_inspect(&i,&value) && i==36 && value==scratch && !issued);
        unsigned mode=original>>1;
        unsigned next=4|(original&1);
        int allowed=mode==0 || mode==2 || mode==32;
        assert(p1_pon_change(i,original,next)==allowed);
        if(allowed) {
            assert(scratch==next && (issued==(original!=next)));
            assert(p1_pon_change(i,next,original) && scratch==original);
        } else assert(!issued && scratch==original);
    }
    issued=0;scratch=0;
    assert(!p1_pon_change(36,0,5) && !p1_pon_change(36,0,2) && !p1_pon_change(36,4,0));
    assert(!p1_pon_change(28,0,4) && !p1_pon_change(512,0,4) && !issued);
    fault=8;assert(!p1_pon_change(36,0,4) && issued==1 && !scratch);
    puts("Primary PON: owner, subtype, command timeout, fixed soft-reboot byte, bit 0 preservation and all 256 starting values PASS");
}
