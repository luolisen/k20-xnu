/* DRV8846 and PM8150L, matched against the live raphael DT and Xiaomi
 * 663db50e. No powered motor in the pad survey. Both hardware gates must
 * be low at each sample. The same staged PWM writes are used for motion. */
struct p1_oem_rate {
    uint8_t cfg,div,lo,hi;
    unsigned requested,actual;
};
struct p1_oem_clock {
    struct p1_oem_rate rate[2];
    unsigned first_us[3],period[3],duty[3],rises[3],falls[3],high[3],n[3];
    bool ok[3],off;
};
static bool
p1_oem_profile(void)
{
    uint64_t size=0;
    const uint8_t *data=hakios_wifi_file("raphael-oem-lift",&size);
    const uint32_t expected[]={625000,52083,625000,50,720,50,5};
    if (!data || size!=8+sizeof(expected) || memcmp(data,"RPTRVL01",8) ||
        memcmp(data+8,expected,sizeof(expected))) return false;
    uint32_t arg=0;
    return PE_parse_boot_argn("ufs_write",&arg,sizeof(arg)) && !arg &&
        PE_parse_boot_argn("modem",&arg,sizeof(arg)) && !arg &&
        PE_parse_boot_argn("cam_session",&arg,sizeof(arg)) && arg==1 &&
        !PE_parse_boot_argn("p1_bus",&arg,sizeof(arg)) &&
        !PE_parse_boot_argn("p1_hobs",&arg,sizeof(arg)) &&
        !PE_parse_boot_argn("p1_join",&arg,sizeof(arg)) &&
        !PE_parse_boot_argn("cam_front_motor",&arg,sizeof(arg));
}
static bool
p1_oem_bound(void)
{
    uint32_t arg=0;
    return p1_oem_profile() && !PE_parse_boot_argn("cam_front_session",&arg,sizeof(arg));
}
/* Cache the checked divider selection with PWREN and nSLEEP forced low.
 * Apply Xiaomi's integer division for odd periods (duty_ns=period>>1).
 * Never infer an unknown LPG peripheral from the requested frequency. */
static bool
p1_oem_get_rate(struct p1_oem_rate *r,unsigned index)
{
    unsigned request=index?52083:625000;
    unsigned actual=index?53333:640000;
    uint8_t cfg,div;
    if (!p1_gates_off() || raphael_motor.subtype!=0x0b || raphael_motor.pwm_saved[6] ||
        !raphael_motor_pwm(request) || !p1_gates_off() ||
        !raphael_motor_read(&raphael_motor.pwm,0x41,&cfg) ||
        !raphael_motor_read(&raphael_motor.pwm,0x42,&div) || !p1_wake_disable()) return false;
    unsigned freq=cfg&3,size=cfg&4?9:6;
    const unsigned divisors[]={1,3,5,6};
    uint64_t ns=(1ull<<(size+(div&7)))*divisors[(div>>5)&3]*1000000000ull;
    if (freq!=3 || (ns+9600000ull)/19200000ull!=actual) return false;
    unsigned duty=((request>>1)<<size)/request;
    r->cfg=cfg;r->div=div;r->lo=(uint8_t)duty;
    r->hi=(raphael_motor.pwm_saved[5]&~1u)|(duty>>8);
    r->requested=request;r->actual=actual;
    return true;
}
static bool
p1_oem_apply(const struct p1_oem_rate *r,bool start)
{
    /* qpnp_lpg_set_pwm_config and qpnp_lpg_pwm_enable. A period change
     * while the output is active does not drop and re-assert both gates. */
    if (leaving || !ml_get_interrupts_enabled() || !raphael_motor.dirty ||
        raphael_motor.subtype!=0x0b || raphael_motor.pwm_saved[6] ||
        !raphael_motor_write(&raphael_motor.pwm,0x41,r->cfg) ||
        !raphael_motor_write(&raphael_motor.pwm,0x42,r->div) ||
        !raphael_motor_write(&raphael_motor.pwm,0x44,r->lo) ||
        !raphael_motor_write(&raphael_motor.pwm,0x45,r->hi) ||
        !raphael_motor_write(&raphael_motor.pwm,0x47,1)) return false;
    if (!start) return true;
    return raphael_motor_write(&raphael_motor.pwm,0x47,1) &&
        raphael_motor_write(&raphael_motor.pwm,0x43,raphael_motor.pwm_saved[3]|0x20) &&
        raphael_motor_write(&raphael_motor.pwm,0x46,0x80);
}
static bool
p1_oem_disable(void)
{
    return p1_wake_disable() && p1_gates_off() &&
        raphael_motor_write(&raphael_motor.pwm,0x43,raphael_motor.pwm_saved[3]&~0x20u) &&
        p1_wake_low() && p1_gates_off();
}
static bool
p1_oem_measure(struct p1_oem_clock *c,unsigned stage)
{
    const struct p1_oem_rate *r=&c->rate[stage==1];
    struct p1_wave w={0};
    if (leaving || !p1_gates_off() || !p1_oem_apply(r,stage==0) || !p1_gates_off()) return false;
    uint64_t begin=mach_absolute_time();
    bool started=false;
    for (unsigned i=0;i<8192 && w.rises<22;i++) {
        uint8_t bits=0;
        if (leaving || !p1_gates_off() || !raphael_motor_read(&raphael_motor.pin,0x10,&bits)) return false;
        uint64_t ns=0;
        absolutetime_to_nanoseconds(mach_absolute_time()-begin,&ns);
        if (ns>=27000000ull) break;
        if (bits&1) {
            c->high[stage]++;
            if (!started) {c->first_us[stage]=(unsigned)(ns/1000);started=true;}
        }
        c->n[stage]++;
        /* Let the preceding period finish across a live clock switch. */
        if (ns>=1500000ull && !p1_wave_sample(&w,ns,bits&1)) return false;
        if (stage!=1) spin_us(15);
    }
    c->rises[stage]=w.rises;c->falls[stage]=w.falls;
    c->ok[stage]=p1_wave_summary(&w,r->actual,&c->period[stage],&c->duty[stage]) && p1_gates_off();
    return c->ok[stage];
}
static bool
p1_oem_clock_test(struct p1_oem_clock *c)
{
    uint8_t input=255;
    bool ready=p1_gates_off() && raphael_motor_read(&raphael_motor.pin,0x43,&input) && !input &&
        p1_route_pwm() && p1_gates_off() && raphael_motor_write(&raphael_motor.pin,0x40,2) &&
        p1_oem_get_rate(&c->rate[0],0) && p1_oem_get_rate(&c->rate[1],1) &&
        p1_oem_disable() && p1_gates_off();
    if (ready) wait_ms(120);
    bool ok=ready && p1_gates_off() && p1_wake_low() && p1_oem_measure(c,0) &&
        p1_oem_measure(c,1) && p1_oem_measure(c,2);
    c->off=p1_gates_off() && p1_oem_disable();
    for (unsigned i=0;i<3;i++)
        say("p1oem: stage=%u n=%u high=%u first_us=%u rise=%u fall=%u period=%u duty=%u ok=%u motor=0\n",
            i,c->n[i],c->high[i],c->first_us[i],c->rises[i],c->falls[i],c->period[i],c->duty[i],c->ok[i]);
    return ok && c->off;
}
static bool
p1_oem_prepare(struct p1_curve *curve,struct p1_oem_clock *clk,bool resume)
{
    if (!p1_oem_bound() || !p1_lift_calibration(curve) ||
        !(resume ? p1_guard_isolated(raphael_motor_init() && p1_lift_idle()) : p1_guard_test()) ||
        !p1_motor_parked() || p1_watch_get() || p1_limit_get() || leaving) return false;
    raphael_motor.dirty=true;
    bool gates=raphael_probe_gpio(&raphael_motor.gpio[2],false) &&
        raphael_probe_gpio(&raphael_motor.gpio[4],false) && p1_gates_off();
    bool timers=gates && p1_pilot_timers();
    bool mode=timers && raphael_probe_gpio(&raphael_motor.gpio[0],false) &&
        raphael_probe_gpio(&raphael_motor.gpio[1],true) && p1_pin_level(0,false) &&
        p1_pin_level(1,true) && p1_gates_off();
    bool checked=mode && p1_oem_clock_test(clk);
    say("p1oem: gates=%u timers=%u mode=%u waveform=%u low=%u motor=0\n",gates,timers,mode,checked,clk->off);
    return checked && p1_gates_off();
}
static bool
p1_oem_release(void)
{
    if (!raphael_motor.dirty) return p1_lift_idle();
    raphael_motor_emergency_stop();
    return !p1_watch_get() && !p1_limit_get() && p1_gates_off() &&
        raphael_motor_restore() && p1_lift_idle();
}
static void
p1_oem_bench(void)
{
    struct p1_oem_clock clk={0};
    struct p1_curve c={0};
    bool ready=p1_oem_prepare(&c,&clk,false);
    bool restored=p1_oem_release();
    say("p1hall: stage=11 ready=%u restore=%u motor=0\n",ready,restored);
}
