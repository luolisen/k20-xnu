/* Xiaomi raphael-p-oss 663db50e, drivers/{rtc/qpnp-rtc,spmi/spmi-pmic-arb}.c
 * The actual SID, peripheral, observer window and EE are checked by rtc.py.
 * Before starting XNU, read just PM8150 RTC via SPMI v5 observer EXT_READL.
 * No access to the SPMI write channel and no setting of RTC or alarm state.
 */
#define P1_RTC_CORE 0x0c440000ULL
#define P1_RTC_CFG  0x0c40a000ULL
#define P1_RTC_OBS  0x0e600000ULL
#ifndef P1_RTC_TEST
static uint32_t p1_rtc_mmio(uint64_t pa) {return *(volatile uint32_t *)(uintptr_t)pa;}
static void p1_rtc_issue(uint64_t obs,uint32_t cmd) {
    *(volatile uint32_t *)(uintptr_t)obs=cmd;
    __asm__ volatile("dsb sy" ::: "memory");
}
#endif
static int p1_rtc_read(uint32_t apid,unsigned reg,unsigned len,uint32_t *result) {
    if(apid>=512 || !((reg==5 && len==1) || (reg==0x46 && len==1) || (reg==0x48 && (len==1 || len==4))))return 0;
    uint64_t obs=P1_RTC_OBS+0x80ULL*apid;
    if(((p1_rtc_mmio(P1_RTC_CORE+0x900+4*apid)>>8)&0xfff)!=0x060)return 0;
    uint64_t start=READ_SYSREG(CNTVCT_EL0),freq=READ_SYSREG(CNTFRQ_EL0);
    if (freq<1000 || freq>1000000000)return 0;
    p1_rtc_issue(obs,(1u<<27)|(reg<<4)|(len-1));
    uint32_t status;
    do {status=p1_rtc_mmio(obs+8);}while(!(status&1) && READ_SYSREG(CNTVCT_EL0)-start<freq/500);
    if((status&0xf)!=1)return 0;
    *result=p1_rtc_mmio(obs+0x18)&(len==1?0xffu:0xffffffffu);
    return 1;
}
static int p1_rtc_sample(uint32_t *secs) {
    uint32_t version=p1_rtc_mmio(P1_RTC_CORE),channel=512;
    if(version<0x50000000u || version>=0x70000000u)return 0;
    for(unsigned n=0;n<512;n++) {
        if(((p1_rtc_mmio(P1_RTC_CORE+0x900+4*n)>>8)&0xfff)!=0x060)continue;
        if(channel==512 || !(p1_rtc_mmio(P1_RTC_CFG+0x700+4*n)&7))channel=n;
    }
    uint32_t sub=0,ctl=0;
    if(channel==512 || !p1_rtc_read(channel,5,1,&sub) || sub!=1 ||
       !p1_rtc_read(channel,0x46,1,&ctl) || !(ctl&0x80))return 0;
    for(unsigned i=0;i<3;i++) {
        uint32_t word,low;
        if(!p1_rtc_read(channel,0x48,4,&word) || !p1_rtc_read(channel,0x48,1,&low))return 0;
        if((word&255)==low){*secs=word;return 1;}
    }
    return 0;
}
static int p1_rtc_number(const char **at,uint32_t *out) {
    const char *s=*at;uint64_t v=0;
    while(*s>='0' && *s<='9') {
        if(s-*at>=10)return 0;
        v=v*10+(*s++-'0');
        if(v>0xffffffffu)return 0;
    }
    if(s==*at)return 0;
    *at=s;*out=(uint32_t)v;return 1;
}
static int p1_rtc_epoch(const char *args,uint64_t *utc) {
    const char *ref=NULL;
    int host_epoch=0;
    for(const char *s=args;*s;s++){
        if(s!=args && s[-1]!=' ')continue;
        if(starts_with(s,"epoch="))host_epoch=1;
        if(starts_with(s,"p1rtc=")){if(ref)return -1;ref=s+6;}
    }
    if(!ref)return 0;
    uint32_t raw,off,now;
    if(host_epoch || !p1_rtc_number(&ref,&raw) || !raw || *ref++!=',' ||
       !p1_rtc_number(&ref,&off) || (*ref && *ref!=' ') || !p1_rtc_sample(&now) || now<raw)return -1;
    uint64_t t=(uint64_t)now+off;
    if(t<1704067200ULL || t>=4102444800ULL)return -1;
    *utc=t;return 1;
}
