/* Mode 10 only. Xiaomi drv8846_move sets direction and nSLEEP before
 * scheduling the PWM work. TI SLLSEK2A §§6.5, 7.3.2 and 7.4: allow 1 ms
 * after power and another 1 ms after nSLEEP. The two original independent
 * GPIO cutoffs include both waits. The only armed period is 640 us.
 * The GPIO10 input buffer was checked in isolated trial 54. */
struct p1_wake_trace {
    unsigned checked,span,rises[2],falls[2],low[2],pulse[2],quiet[2],after[2];
    unsigned power_us[2],sleep_us[2],edge_us[2];
    int16_t history[40][3];
    unsigned segments[40],used;
    bool cleanup;
};
static uint64_t
p1_wake_us(uint64_t begin)
{
    uint64_t ns=0;
    absolutetime_to_nanoseconds(mach_absolute_time()-begin,&ns);
    return ns/1000;
}
static bool
p1_wake_low(void)
{
    uint8_t on=0xff,bits=0xff;
    return raphael_motor_read(&raphael_motor.pwm,0x46,&on) && !on &&
        raphael_motor_read(&raphael_motor.pin,0x10,&bits) && !(bits&1);
}
static bool
p1_wake_disable(void)
{
    if (!p1_gates_off() || raphael_motor.pwm_saved[6]!=0 ||
        !raphael_motor_write(&raphael_motor.pwm,0x46,0)) return false;
    spin_us(700);
    for (unsigned i=0;i<16;i++) {
        if (!p1_gates_off() || !p1_wake_low()) return false;
        spin_us(50);
    }
    return p1_gates_off();
}
static bool
p1_wake_configure(void)
{
    uint8_t input=255;
    return p1_gates_off() && !leaving && raphael_motor.subtype==0x0b &&
        raphael_motor_read(&raphael_motor.pin,0x43,&input) && !input &&
        raphael_motor_write(&raphael_motor.pin,0x40,2) && p1_gates_off() &&
        raphael_motor_pwm(625000) && p1_gates_off() && p1_wake_disable();
}
/* Separate from the generic home test. Require 32 fresh, changing samples
 * close to the externally witnessed reference. Never learn on this boot. */
static bool
p1_wake_check(struct p1_wake_trace *w,struct p1_hall *h,const struct p1_curve *c)
{
    uint64_t last=0;
    unsigned lo=~0u,hi=0;
    for (unsigned i=0;i<32;i++) {
        struct p1_location p={0};int16_t v[3]={0};
        if (!p1_gates_off() || p1_limit_get() || p1_watch_get() || leaving ||
            !p1_wake_low() || !p1_hall_sample(h,v) || !p1_locate(c,v,&p) ||
            !p.home || p.top || p.nearest || p.q10<256 || p.q10>=512 ||
            p1_distance2(c->row[10],v)*256>=c->gap2 || !p1_gates_off()) return false;
        uint64_t now=ios_ms();
        if (last && (now<last+5 || now-last>16)) return false;
        last=now;
        if (p.q10<lo) lo=p.q10;
        if (p.q10>hi) hi=p.q10;
        w->span=hi-lo;
        w->checked++;
        if (w->span>20) return false;
    }
    return w->span && p1_wake_low();
}
static bool
p1_wake_pulse(struct p1_wake_trace *w,unsigned j)
{
    uint64_t wake=mach_absolute_time();
    spin_us(1100);
    uint64_t waited=p1_wake_us(wake);
    w->sleep_us[j]=(unsigned)waited;
    if (waited<1000 || waited>2500 || !p1_pilot_alive() ||
        !p1_pin_level(2,true) || !p1_pin_level(4,true) || !p1_pin_level(3,j!=0) ||
        !p1_pin_level(0,false) || !p1_pin_level(1,true) || !p1_wake_low()) return false;
    w->quiet[j]=1;
    uint64_t start=mach_absolute_time();
    if (!p1_pilot_alive() || !raphael_motor_write(&raphael_motor.pwm,0x46,0x80)) return false;
    w->pulse[j]=1;
    unsigned level=0;
    for (unsigned i=0;i<160 && w->rises[j]<2;i++) {
        uint8_t bits=0;
        if (!p1_pilot_alive() || !p1_pin_level(2,true) || !p1_pin_level(4,true) ||
            !raphael_motor_read(&raphael_motor.pin,0x10,&bits)) return false;
        uint64_t elapsed=p1_wake_us(start);
        if (elapsed>2200) return false;
        if ((bits&1)!=level) {
            level=bits&1;
            if (level) w->rises[j]++; else w->falls[j]++;
        }
        spin_us(15);
    }
    w->edge_us[j]=(unsigned)p1_wake_us(start);
    return w->rises[j]==2 && w->falls[j]==1 && p1_pilot_alive();
}
