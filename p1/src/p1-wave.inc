/* Verify PM8150L GPIO10 using its own digital input buffer and RT_STS.
 * No power enables. Xiaomi pinctrl-spmi-gpio.c: LV/MV combined mode 2,
 * ordinary input buffer, register 0x10 bit 0. Do not touch DIG_IN_CTL. */
struct p1_wave {
    uint64_t first,last,edge_high,high_ns,prev,worst_gap;
    unsigned n,rises,falls,high,level;
    bool seen,started;
};
static bool
p1_wave_sample(struct p1_wave *w,uint64_t ns,unsigned value)
{
    if (value>1 || (w->n && ns<=w->prev) || ns>30000000ull || w->n>=8192) return false;
    if (w->n && ns-w->prev>w->worst_gap) w->worst_gap=ns-w->prev;
    w->prev=ns;w->n++;w->high+=value;
    if (w->seen && value!=w->level) {
        if (value) {
            if (!w->started) {w->first=ns;w->started=true;}
            w->last=ns;w->edge_high=ns;w->rises++;
        } else if (w->started) {
            w->falls++;w->high_ns+=ns-w->edge_high;
        }
    }
    w->level=value;w->seen=true;
    return true;
}
static bool
p1_wave_summary(const struct p1_wave *w,unsigned target,unsigned *period,unsigned *duty)
{
    *period=*duty=0;
    if (w->rises<9 || w->last<=w->first || !w->falls || !w->n) return false;
    *period=(unsigned)((w->last-w->first)/(w->rises-1u));
    if (!*period) return false;
    *duty=(unsigned)(1000ull*w->high_ns/(w->falls*(uint64_t)*period));
    return *duty>=400 && *duty<=600 && *period>=target*95/100 && *period<=target*105/100;
}
static bool
p1_measure_pwm(unsigned request,unsigned target)
{
    struct p1_wave w={0};
    if (!p1_gates_off() || !raphael_motor_pwm(request) || !p1_gates_off()) return false;
    spin_us(1500);
    uint64_t start=mach_absolute_time();
    unsigned period=0,duty=0;
    bool good=true;
    for (unsigned i=0;i<8192 && w.rises<25;i++) {
        uint8_t bits=0;
        if (leaving || !p1_gates_off() || !raphael_motor_read(&raphael_motor.pin,0x10,&bits)) {
            good=false;break;
        }
        uint64_t ns=0;
        absolutetime_to_nanoseconds(mach_absolute_time()-start,&ns);
        if (ns>=22000000ull) break;
        if (!p1_wave_sample(&w,ns,bits&1)) {good=false;break;}
        if (request==625000) spin_us(15);
    }
    bool match=good && p1_gates_off() && p1_wave_summary(&w,target,&period,&duty);
    say("p1wave: request=%u samples=%u high=%u rises=%u falls=%u period_ns=%u duty_permille=%u max_gap_ns=%llu match=%u motor=0\n",
        request,w.n,w.high,w.rises,w.falls,period,duty,w.worst_gap,match);
    return match;
}
static bool
p1_wave_test(void)
{
    if (!p1_guard_test() || !p1_motor_parked()) return false;
    raphael_motor.dirty=true;
    uint8_t input=255;
    bool ready=raphael_probe_gpio(&raphael_motor.gpio[2],false) &&
        raphael_probe_gpio(&raphael_motor.gpio[4],false) && p1_gates_off() &&
        raphael_motor_read(&raphael_motor.pin,0x43,&input) && !input &&
        p1_route_pwm() && raphael_motor_write(&raphael_motor.pin,0x40,2) && p1_gates_off();
    bool slow=ready && p1_measure_pwm(625000,640000);
    bool fast=slow && p1_measure_pwm(52083,53333);
    raphael_motor_emergency_stop();
    bool off=p1_gates_off();
    bool restored=off && raphael_motor_restore() && p1_lift_idle();
    bool stationary=restored && p1_lift_observe();
    say("p1wave: ready=%u input=%u slow=%u fast=%u off=%u restored=%u stationary=%u motor=0\n",
        ready,input,slow,fast,off,restored,stationary);
    return slow && fast && off && restored && stationary;
}
