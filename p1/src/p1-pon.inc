/* PM8150 primary PON, SID 0, peripheral 08. Only subtype and soft
 * reboot scratch are read. An accepted ABL request preserves bit zero.
 * Source: MiCode 663db50e, qpnp-power-on.c and spmi-pmic-arb.c.
 * No PON reset timing, power-off control, charge or alarm register access. */
#define P1_PON_WRITER 0x0c600000ULL
#define P1_PON_SUBTYPE 0x05U
#define P1_PON_SCRATCH 0x8fU
#define P1_PON_GEN2_PRIMARY 4U
#define P1_PON_BOOTLOADER 2U
static int p1_pon_owner(uint32_t i) {
    return i<512 && ((p1_rtc_mmio(P1_RTC_CORE+0x900+4*i)>>8)&0xfff)==8 &&
        !(p1_rtc_mmio(P1_RTC_CFG+0x700+4*i)&7);
}
static int p1_pon_transfer(uint64_t base,uint32_t cmd) {
    uint64_t freq=READ_SYSREG(CNTFRQ_EL0),start=READ_SYSREG(CNTVCT_EL0);
    if(freq<1000 || freq>1000000000)return 0;
    p1_rtc_issue(base,cmd);
    uint32_t st;
    do {st=p1_rtc_mmio(base+8);}while(!(st&1) && READ_SYSREG(CNTVCT_EL0)-start<freq/500);
    return (st&15)==1;
}
static int p1_pon_read(uint32_t i,unsigned reg,uint32_t *value) {
    if((reg!=P1_PON_SUBTYPE && reg!=P1_PON_SCRATCH) || !p1_pon_owner(i))return 0;
    uint64_t base=P1_RTC_OBS+0x80ULL*i;
    if(!p1_pon_transfer(base,(1U<<27)|(reg<<4)))return 0;
    *value=p1_rtc_mmio(base+0x18)&255;
    return p1_pon_owner(i);
}
static int p1_pon_inspect(uint32_t *index,uint32_t *value) {
    uint32_t version=p1_rtc_mmio(P1_RTC_CORE),chosen=512,sub=0,again=0;
    if(version<0x50000000u || version>=0x70000000u)return 0;
    for(unsigned i=0;i<512;i++) {
        if(!p1_pon_owner(i))continue;
        if(chosen!=512)return 0;
        chosen=i;
    }
    if(chosen==512 || !p1_pon_read(chosen,P1_PON_SUBTYPE,&sub) || sub!=P1_PON_GEN2_PRIMARY ||
       !p1_pon_read(chosen,P1_PON_SCRATCH,value) || !p1_pon_read(chosen,P1_PON_SCRATCH,&again) ||
       again!=*value)return 0;
    *index=chosen;return 1;
}
static int p1_pon_reason_known(uint32_t value) {
    return value<=255 && ((value>>1)==0 || (value>>1)==0x20 || (value>>1)==P1_PON_BOOTLOADER);
}
static int p1_pon_change(uint32_t channel,uint32_t from,uint32_t to) {
    uint32_t before=0,current=0,sub=0;
    if(!p1_pon_reason_known(from) || !p1_pon_reason_known(to) || ((from^to)&1) ||
       ((from>>1)!=P1_PON_BOOTLOADER && (to>>1)!=P1_PON_BOOTLOADER) ||
       !p1_pon_read(channel,P1_PON_SUBTYPE,&sub) || sub!=P1_PON_GEN2_PRIMARY ||
       !p1_pon_read(channel,P1_PON_SCRATCH,&before) || before!=from || !p1_pon_owner(channel))return 0;
    if(from==to)return 1;
    uint64_t base=P1_PON_WRITER+0x10000ULL*channel;
    p1_rtc_issue(base+0x10,to);
    return p1_pon_owner(channel) && p1_pon_transfer(base,P1_PON_SCRATCH<<4) &&
        p1_pon_read(channel,P1_PON_SCRATCH,&current) && current==to;
}
