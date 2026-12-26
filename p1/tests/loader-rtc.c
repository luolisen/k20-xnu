#include <stdint.h>
#include <stdio.h>
#include <assert.h>
#include <string.h>
#define P1_RTC_TEST 1
static uint32_t p1_rtc_mmio(uint64_t pa);
static void p1_rtc_issue(uint64_t obs,uint32_t cmd);
static uint64_t counter;
#define CNTFRQ_EL0 1
#define CNTVCT_EL0 2
#define READ_SYSREG(r) ((r)==1?19200000ULL:(counter+=640))
static int starts_with(const char *s,const char *p){return !strncmp(s,p,strlen(p));}
#include "p1-rtc.inc"
static int fault,issued,words;
static unsigned last;
static uint32_t p1_rtc_mmio(uint64_t pa){
    uint64_t obs=P1_RTC_OBS+0x80*39;
    if(pa==P1_RTC_CORE)return fault==1?0x40000000:0x50000000;
    if(pa>=P1_RTC_CORE+0x900 && pa<P1_RTC_CORE+0x1100){
        int n=(pa-P1_RTC_CORE-0x900)/4;
        return (fault!=2 && (n==13 || n==39))?0x6000:0;
    }
    if(pa==P1_RTC_CFG+0x700+39*4)return 0;
    if(pa==obs+8)return fault==3?0:(fault==4?5:1);
    if(pa==obs+0x18){
        if(last==0x50)return fault==5?2:1;
        if(last==0x460)return fault==6?0:128;
        if(last==0x483){words++;return fault==7&&words==1?0x1234ff:0x123500;}
        if(last==0x480)return fault==8?2:0;
    }
    assert(0);return 0;
}
static void p1_rtc_issue(uint64_t obs,uint32_t cmd){
    assert(obs==P1_RTC_OBS+0x80*39 && cmd>>27==1);
    last=cmd&0x7ffffff;
    assert(last==0x50 || last==0x460 || last==0x483 || last==0x480);
    issued++;
}
int main(void){
    uint64_t v=0;
    assert(!p1_rtc_epoch("epoch=42",&v)&&!issued);
    const char *bad[]={"p1rtc=1,2 epoch=2","p1rtc=1,4294967296","p1rtc=0,0","p1rtc=1,3 p1rtc=1,3","p1rtc=,","p1rtc=1,","p1rtc=12,34x","p1rtc=1"};
    for(unsigned i=0;i<sizeof(bad)/sizeof(*bad);i++)assert(p1_rtc_epoch(bad[i],&v)<0&&!issued);
    const char *args="cpus=7 p1rtc=1111,1790000000 gpu=1";
    for(int i=0;i<=8;i++){
        fault=i;counter=0;issued=0;words=0;v=0;
        int rc=p1_rtc_epoch(args,&v);
        if(i==0 || i==7)assert(rc==1 && v==1790000000ULL+0x123500 && words==(i?2:1));
        else assert(rc<0 && v==0);
    }
    fault=0;
    assert(p1_rtc_epoch("p1rtc=4294967295,1790000000",&v)<0);
    assert(p1_rtc_epoch("p1rtc=1111,2",&v)<0);
    puts("RTC v5 map, observer opcodes, rollover, timeout, range and reset checks PASS");
}
