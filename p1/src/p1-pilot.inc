/* Short-stroke, low-speed engineering test, only in a RAM diagnostic.
 * The non-renewable timer bounds a leg even if the sample watchdog is being
 * replaced when a thread is preempted. Neither callback touches I2C or SPMI. */
#include "p1-stroke.h"
static timer_call_data_t p1_limit_timer;
static uint32_t p1_limit_seq,p1_limit_state;
static bool p1_limit_ready;
static bool p1_pilot_attempted;
static uint32_t
p1_limit_get(void)
{
    return __atomic_load_n(&p1_limit_state,__ATOMIC_ACQUIRE);
}
static void
p1_limit_cut(void *unused,void *arg)
{
    (void)unused;
    uint32_t token=(uint32_t)(uintptr_t)arg;
    if (token && token<P1_TRIPPED && __sync_bool_compare_and_swap(&p1_limit_state,token,P1_EXPIRING)) {
        raphael_motor_emergency_stop();
        __atomic_store_n(&p1_limit_state,P1_TRIPPED,__ATOMIC_RELEASE);
    }
}
static bool
p1_limit_begin(unsigned ms)
{
    if (!ml_get_interrupts_enabled() || leaving || !raphael_motor.dirty || !p1_gates_off() ||
        p1_limit_get() || p1_limit_seq>=P1_TRIPPED-1 || !ms || ms>48) return false;
    if (!p1_limit_ready) {
        timer_call_setup(&p1_limit_timer,p1_limit_cut,NULL);
        p1_limit_ready=true;
    }
    uint64_t deadline=0;
    clock_interval_to_deadline(ms,NSEC_PER_MSEC,&deadline);
    uint32_t token=++p1_limit_seq;
    if (!__sync_bool_compare_and_swap(&p1_limit_state,0,token)) return false;
    timer_call_enter1(&p1_limit_timer,(void *)(uintptr_t)token,deadline,TIMER_CALL_SYS_CRITICAL);
    return p1_limit_get()==token;
}
static bool
p1_limit_end(bool expected)
{
    raphael_motor_emergency_stop();
    if (p1_limit_ready) timer_call_cancel(&p1_limit_timer);
    for (unsigned i=0;i<200 && p1_limit_get()==P1_EXPIRING;i++) spin_us(10);
    uint32_t state=p1_limit_get();
    if (state==P1_EXPIRING || !__sync_bool_compare_and_swap(&p1_limit_state,state,0)) return false;
    return p1_gates_off() && (expected?state==P1_TRIPPED:(state && state==p1_limit_seq));
}
static bool
p1_pilot_timers(void)
{
    uint64_t start=ios_ms();
    bool armed=p1_limit_begin(20) && p1_watch_arm(30);
    if (armed) {
        for (unsigned i=0;i<700 && ios_ms()-start<32 && p1_limit_get()!=P1_TRIPPED;i++) spin_us(50);
    }
    uint64_t elapsed=ios_ms()-start;
    bool first=p1_watch_finish(false),second=p1_limit_end(true);
    return armed && first && second && elapsed>=19 && elapsed<=26;
}
static bool
p1_pilot_alive(void)
{
    return !leaving && ml_get_interrupts_enabled() && raphael_motor.dirty &&
        p1_limit_seq && p1_limit_get()==p1_limit_seq && p1_watch_seq && p1_watch_get()==p1_watch_seq;
}
static bool
p1_pin_level(unsigned index,bool high)
{
    vm_offset_t base=raphael_motor.gpio[index].base;
    return (rd(base)&0x3ffu)==0x200u && (rd(base+4)&3u)==(high?3u:0u);
}
#include "p1-wake.inc"
struct p1_leg {unsigned n,ms,q[4];bool requested,off,armed;};
static bool
p1_pilot_sample(struct p1_pilot *s,struct p1_hall *h,const struct p1_curve *c,bool *stop,struct p1_wake_trace *w)
{
    int16_t v[3]={0};
    struct p1_location p={0};
    *stop=true;
    if (leaving) return p1_trip_set(s,P1_CANCELLED);
    if (!p1_hall_sample(h,v)) return p1_trip_set(s,P1_NO_DATA);
    if (w) {
        if (w->used>=40) return p1_trip_set(s,P1_INVALID_STATE);
        memcpy(w->history[w->used],v,sizeof(v));
        w->segments[w->used++]=(unsigned)s->phase;
    }
    if (!p1_locate(c,v,&p)) return p1_trip_set(s,P1_FIELD);
    return p1_pilot_feed(s,&p,ios_ms(),stop);
}
static bool
p1_pilot_stationary(struct p1_pilot *s,struct p1_hall *h,const struct p1_curve *c,struct p1_wake_trace *w)
{
    enum p1_phase phase=s->phase;
    if (phase!=P1_REST && phase!=P1_COAST && phase!=P1_VERIFY)
        return p1_trip_set(s,P1_INVALID_STATE);
    for (unsigned i=0;i<8;i++) {
        bool stop=true;
        if (!p1_gates_off() || p1_limit_get() || p1_watch_get()) return p1_trip_set(s,P1_GATE);
        if (!p1_pilot_sample(s,h,c,&stop,w)) return false;
    }
    return s->phase!=phase && !s->trip;
}
static bool
p1_pilot_leg(struct p1_pilot *s,struct p1_hall *h,const struct p1_curve *c,struct p1_leg *leg,struct p1_wake_trace *w)
{
    bool up=s->phase==P1_RISE;
    unsigned j=up?0:1;
    if (w) {
        w->low[j]=p1_gates_off() && p1_wake_low() && w->checked==32;
        if (!w->low[j]) return p1_trip_set(s,P1_GATE);
    }
    if (s->trip || leg->requested || (!up && s->phase!=P1_FALL) || (up?s->rise:(!s->rise || s->fall)) ||
        !p1_gates_off() || p1_limit_get() || p1_watch_get() || leaving ||
        !p1_pin_level(0,false) || !p1_pin_level(1,true) ||
        !raphael_probe_gpio(&raphael_motor.gpio[3],!up) || !p1_pin_level(3,!up))
        return p1_trip_set(s,P1_GATE);
    uint64_t start=ios_ms();
    leg->armed=p1_limit_begin(48) && p1_watch_arm(20);
    if (!leg->armed || !p1_pilot_alive()) p1_trip_set(s,P1_WATCH);
    if (!s->trip) {
        /* Power first, sleep is still low. If either timer fires between
         * writes the other gate stays low. Never reassert either gate. */
        if (!raphael_probe_gpio(&raphael_motor.gpio[4],true) || !p1_pin_level(4,true) ||
            !p1_pin_level(2,false)) p1_trip_set(s,P1_GATE);
        if (w) {
            uint64_t powered=mach_absolute_time();
            spin_us(1100);
            uint64_t elapsed=p1_wake_us(powered);
            w->power_us[j]=(unsigned)elapsed;
            if (elapsed<1000 || elapsed>2500 || !p1_wake_low() ||
                !p1_pin_level(2,false) || !p1_pin_level(4,true)) p1_trip_set(s,P1_GATE);
        } else spin_us(1000);
        if (!s->trip && (!p1_pilot_alive() || ios_ms()-start>3)) p1_trip_set(s,P1_WATCH);
    }
    if (!s->trip) {
        leg->requested=true;
        if (up) s->rise=true;else s->fall=true;
        if (!raphael_probe_gpio(&raphael_motor.gpio[2],true) ||
            !p1_pin_level(2,true) || !p1_pin_level(4,true)) p1_trip_set(s,P1_GATE);
    }
    if (w && !s->trip && !p1_wake_pulse(w,j)) p1_trip_set(s,P1_GATE);
    while (!s->trip && leg->n<4) {
        if (!p1_pilot_alive() || ios_ms()-start>=45) {p1_trip_set(s,P1_WATCH);break;}
        bool stop=true;
        if (!p1_pilot_sample(s,h,c,&stop,w)) break;
        leg->q[leg->n++]=s->prev;
        if (!p1_pilot_alive()) {p1_trip_set(s,P1_WATCH);break;}
        if (stop) break;
        if (!p1_pin_level(2,true) || !p1_pin_level(4,true) || !p1_pin_level(3,!up) ||
            !p1_watch_arm(20)) {p1_trip_set(s,P1_WATCH);break;}
    }
    raphael_motor_emergency_stop();
    leg->ms=(unsigned)(ios_ms()-start);
    bool watch=p1_watch_finish(false),limit=p1_limit_end(false);
    leg->off=p1_gates_off();
    if (!watch || !limit || !leg->off || leg->ms>48) p1_trip_set(s,P1_WATCH);
    if (w) {
        w->after[j]=leg->off && p1_wake_disable();
        if (!w->after[j]) p1_trip_set(s,P1_GATE);
    }
    if (s->phase!=(up?P1_COAST:P1_VERIFY)) p1_trip_set(s,P1_INVALID_STATE);
    return !s->trip;
}
static bool
p1_pilot_run(struct p1_wake_trace *w)
{
    struct p1_curve c={0};
    struct p1_hall h={0};
    struct p1_pilot s={0};
    struct p1_leg legs[2]={0};
    if (p1_pilot_attempted || !p1_guard_test() || !p1_lift_calibration(&c) || !p1_motor_parked()) {
        say("p1pilot: rejected before motion motor=0\n");return false;
    }
    p1_pilot_attempted=true;
    hakios_p1_se4_enter();
    raphael_motor.dirty=true;
    bool gates=raphael_probe_gpio(&raphael_motor.gpio[2],false) &&
        raphael_probe_gpio(&raphael_motor.gpio[4],false) && p1_gates_off();
    bool timers=gates && p1_pilot_timers();
    bool ready=timers && p1_gates_off() && raphael_probe_gpio(&raphael_motor.gpio[0],false) &&
        raphael_probe_gpio(&raphael_motor.gpio[1],true) && p1_route_pwm() &&
        (w?p1_wake_configure():raphael_motor_pwm(625000)) && p1_gates_off();
    bool opened=ready && p1_hall_open(&h);
    bool streaming=opened && p1_hall_mode(&h,true);
    if (!streaming) p1_trip_set(&s,P1_POWER);
    if (streaming && w && !p1_wake_check(w,&h,&c)) p1_trip_set(&s,P1_UNSTABLE);
    bool pass=streaming && !s.trip && p1_pilot_stationary(&s,&h,&c,w) &&
        p1_pilot_leg(&s,&h,&c,&legs[0],w) && p1_pilot_stationary(&s,&h,&c,w) &&
        p1_pilot_leg(&s,&h,&c,&legs[1],w) && p1_pilot_stationary(&s,&h,&c,w);
    raphael_motor_emergency_stop();
    bool off=p1_gates_off();
    bool down=opened && p1_hall_mode(&h,false);
    bool clean=p1_hall_close(&h);
    bool restore=off && !p1_watch_get() && !p1_limit_get() && raphael_motor_restore() && p1_lift_idle();
    hakios_p1_se4_leave();
    pass=pass && s.closed && s.phase==P1_DONE && !s.trip && down && clean && restore;
    if (w) w->cleanup=down && clean && restore && off;
    if (!pass) raphael_motor.fault=true;
    if (w) {
        say("p1wake: check=%u span=%u samples=%u\n",w->checked,w->span,w->used);
        for (unsigned i=0;i<w->used;i++) {
            int16_t *v=w->history[i];
            say("p1wake-private: i=%u phase=%u xyz=%d,%d,%d\n",i,w->segments[i],v[0],v[1],v[2]);
        }
        for (unsigned j=0;j<2;j++)
            say("p1wake: leg=%u low=%u power_us=%u sleep_us=%u quiet=%u pulse=%u rises=%u falls=%u edge_us=%u after=%u\n",
                j,w->low[j],w->power_us[j],w->sleep_us[j],w->quiet[j],w->pulse[j],w->rises[j],w->falls[j],w->edge_us[j],w->after[j]);
    }
    for (unsigned i=0;i<2;i++) {
        struct p1_leg *leg=legs+i;
        say("p1pilot: leg=%u armed=%u command=%u n=%u ms=%u off=%u q=%u,%u,%u,%u\n",
            i,leg->armed,leg->requested,leg->n,leg->ms,leg->off,leg->q[0],leg->q[1],leg->q[2],leg->q[3]);
    }
    say("p1pilot: timers=%u ready=%u base=%u peak=%u away=%u back=%u phase=%u trip=%u off=%u down=%u clean=%u restored=%u ok=%u motor=%u\n",
        timers,ready,s.base,s.peak,s.away,s.back,s.phase,s.trip,off,down,clean,restore,pass,s.rise||s.fall);
    return pass;
}

static bool
p1_pilot_test(void)
{
    return p1_pilot_run(NULL);
}
