/* Passive AKM09970 observations on the previously verified SE4 pins.
 * Triggered only in the retracted front + rear RAM profile. The sole
 * sampler is the existing battery poll thread, outside its SE4 critical
 * section. No motor pin, PWM or calibration change is permitted here. */
static bool p1_monitor_enabled;
static unsigned p1_monitor_groups;
static void
p1_monitor_enable(void)
{
    uint32_t value=0;
    if (!PE_parse_boot_argn("p1_hobs",&value,sizeof(value)) || value!=1 ||
        !PE_parse_boot_argn("ufs_write",&value,sizeof(value)) || value ||
        !PE_parse_boot_argn("p1_join",&value,sizeof(value)) || value!=1 ||
        !PE_parse_boot_argn("cam_session",&value,sizeof(value)) || value!=1 ||
        !PE_parse_boot_argn("cam_af",&value,sizeof(value)) || value!=3 ||
        !PE_parse_boot_argn("cam_front_motor",&value,sizeof(value)) || value ||
        leaving || !raphael_motor.ready || raphael_motor.dirty || raphael_motor.fault ||
        raphael_motor.up || p1_monitor_groups) return;
    __atomic_store_n(&p1_monitor_enabled,true,__ATOMIC_RELEASE);
    say("P1rest: enabled groups=48 samples=8 motor=0\n");
}
static void
p1_monitor_stop(void)
{
    /* Called from the scheduler-enabled shutdown path. Pair with the
     * second enabled test after acquiring SE4. An in-progress observation
     * powers the device down and restores pins before dropping this lock. */
    if (!__atomic_exchange_n(&p1_monitor_enabled,false,__ATOMIC_ACQ_REL)) return;
    hakios_p1_se4_enter();
    unsigned groups=p1_monitor_groups;
    hakios_p1_se4_leave();
    say("P1rest: stopped groups=%u motor=0\n",groups);
}

void hakios_p1_hall_tick(void);
void
hakios_p1_hall_tick(void)
{
    if (!__atomic_load_n(&p1_monitor_enabled,__ATOMIC_ACQUIRE) || leaving || !ml_get_interrupts_enabled()) return;
    hakios_p1_se4_enter();
    if (!__atomic_load_n(&p1_monitor_enabled,__ATOMIC_ACQUIRE) || leaving || p1_monitor_groups>=48 ||
        !raphael_motor.ready || raphael_motor.dirty || raphael_motor.up || raphael_motor.fault) {
        hakios_p1_se4_leave();
        return;
    }
    struct p1_hall h={0};
    int16_t v[8][3]={{0}};
    uint64_t ms[8]={0};
    unsigned group=++p1_monitor_groups,n=0;
    bool open=p1_hall_open(&h);
    bool running=open && p1_hall_mode(&h,true);
    uint64_t start=ios_ms();
    while (running && n<8 && !leaving &&
           __atomic_load_n(&p1_monitor_enabled,__ATOMIC_ACQUIRE)) {
        if (!p1_hall_sample(&h,v[n])) break;
        ms[n]=ios_ms()-start;
        if (ms[n]>115 || (n && (ms[n]<=ms[n-1] || ms[n]-ms[n-1]>25))) break;
        n++;
    }
    bool down=open && p1_hall_mode(&h,false);
    bool clean=p1_hall_close(&h);
    bool valid=n==8 && down && clean;
    /* Raw samples are restricted to the Mac's private diagnostic logs. */
    for (unsigned j=0;j<n;j++)
        say("P1rest-private: group=%u i=%u t=%llu xyz=%d,%d,%d\n",group,j,ms[j],v[j][0],v[j][1],v[j][2]);
    say("P1rest: group=%u start=%llu n=%u down=%u clean=%u valid=%u motor=0\n",group,start,n,down,clean,valid);
    if (!valid || group==48) __atomic_store_n(&p1_monitor_enabled,false,__ATOMIC_RELEASE);
    hakios_p1_se4_leave();
}
