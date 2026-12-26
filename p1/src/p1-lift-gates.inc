/* Guard the DRV8846 at the TLMM gates, without waiting for SPMI or I2C.
 * In stage 5 SLEEP and PWREN must both remain low. The timer is deliberately
 * allowed to fire with the motor isolated, including while PWM is enabled. */
#include <kern/timer_call.h>
#define P1_EXPIRING (~0u)
#define P1_TRIPPED (~1u)
static timer_call_data_t p1_lift_timer;
static bool p1_lift_timer_ready;
static uint32_t p1_watch_seq;
static uint32_t p1_watch_state;
static bool
p1_gates_off(void)
{
    for (unsigned i=2;i<=4;i+=2) {
        vm_offset_t base=raphael_motor.gpio[i].base;
        if (!base || (rd(base)&0x3ffu)!=0x200u || (rd(base+4)&3u)) return false;
    }
    return true;
}
static void
p1_cutoff(void *unused,void *arg)
{
    (void)unused;
    uint32_t stamp=(uint32_t)(uintptr_t)arg;
    if (stamp && stamp<P1_TRIPPED && __sync_bool_compare_and_swap(&p1_watch_state,stamp,P1_EXPIRING)) {
        raphael_motor_emergency_stop();
        __atomic_store_n(&p1_watch_state,P1_TRIPPED,__ATOMIC_RELEASE);
    }
}
static uint32_t
p1_watch_get(void)
{
    return __atomic_load_n(&p1_watch_state,__ATOMIC_ACQUIRE);
}
static bool
p1_watch_arm(uint32_t ms)
{
    if (leaving || !ml_get_interrupts_enabled() || !raphael_motor.dirty || !ms || ms>30 ||
        p1_watch_seq>=P1_TRIPPED-1) return false;
    if (!p1_lift_timer_ready) {
        timer_call_setup(&p1_lift_timer,p1_cutoff,NULL);
        p1_lift_timer_ready=true;
    }
    uint32_t was=p1_watch_get();
    if (was>=P1_TRIPPED || (was && was!=p1_watch_seq)) return false;
    uint64_t until=0;
    clock_interval_to_deadline(ms,NSEC_PER_MSEC,&until);
    uint32_t token=++p1_watch_seq;
    if (!__sync_bool_compare_and_swap(&p1_watch_state,was,token)) return false;
    timer_call_enter1(&p1_lift_timer,(void *)(uintptr_t)token,until,TIMER_CALL_SYS_CRITICAL);
    return p1_watch_get()==token;
}
/* The caller must first cut power. Static storage persists across callbacks.
 * A callback dequeued before cancellation will fail the generation check. */
static bool
p1_watch_finish(bool expect_expiry)
{
    raphael_motor_emergency_stop();
    if (p1_lift_timer_ready) timer_call_cancel(&p1_lift_timer);
    for (unsigned i=0;i<200 && p1_watch_get()==P1_EXPIRING;i++) spin_us(10);
    uint32_t state=p1_watch_get();
    if (state==P1_EXPIRING || !__sync_bool_compare_and_swap(&p1_watch_state,state,0)) return false;
    return p1_gates_off() && (expect_expiry?state==P1_TRIPPED:(state==p1_watch_seq && state!=0));
}
static bool
p1_motor_parked(void)
{
    if (!p1_lift_idle() || raphael_motor.subtype!=0x0b || !ml_get_interrupts_enabled() || leaving)
        return false;
    for (unsigned i=0;i<5;i++) {
        struct raphael_probe_pin *p=&raphael_motor.gpio[i];
        if ((p->cfg&0x23cu) || (p->io&2u) || rd(p->base)!=p->cfg ||
            ((rd(p->base+4)^p->io)&3u)) return false;
    }
    return true;
}
static bool
p1_route_pwm(void)
{
    /* PM8150L GPIO10, FUNC1. Confirmed by the two phandles on ti,drv8846@0,
     * pinctrl-spmi-gpio.c and the board's power-source and drive strength. */
    const uint8_t config[]={1,1,5,2,3,0x80};
    for (unsigned i=0;i<sizeof(config);i++) {
        if (!p1_gates_off() || !raphael_motor_write(&raphael_motor.pin,raphael_motor_pin_regs[i],config[i]))
            return false;
    }
    return p1_gates_off();
}
static bool
p1_guard_isolated(bool observed)
{
    if (!observed || !p1_motor_parked()) {
        say("p1guard: refused before PWM, motor=0\n");
        return false;
    }
    raphael_motor.dirty=true;
    bool gates=raphael_probe_gpio(&raphael_motor.gpio[2],false) &&
        raphael_probe_gpio(&raphael_motor.gpio[4],false) && p1_gates_off();
    bool route=gates && p1_route_pwm();
    bool slow=route && raphael_motor_pwm(625000) && p1_gates_off();
    bool fast=slow && raphael_motor_pwm(52083) && p1_gates_off();
    bool cancelled=false,expired=false;
    uint64_t elapsed=0;
    if (fast && p1_watch_arm(30)) {
        uint32_t old=p1_watch_seq;
        bool armed=p1_watch_arm(30);
        if (armed) p1_cutoff(NULL,(void *)(uintptr_t)old);
        cancelled=p1_watch_finish(false) && armed;
    }
    if (cancelled && p1_gates_off()) {
        uint64_t start=ios_ms();
        if (p1_watch_arm(20)) {
            for (unsigned i=0;i<1000 && ios_ms()-start<45 && p1_watch_get()!=P1_TRIPPED;i++)
                spin_us(50);
            elapsed=ios_ms()-start;
            expired=p1_watch_finish(true) && elapsed>=19 && elapsed<=30;
        }
    }
    raphael_motor_emergency_stop();
    bool off=p1_gates_off();
    bool restored=!p1_watch_get() && off && raphael_motor_restore() && p1_lift_idle();
    bool pass=gates && slow && fast && cancelled && expired && off && restored;
    if (!pass) raphael_motor.fault=true;
    say("p1guard: gates=%u route=%u slow=%u fast=%u cancel=%u expiry=%u ms=%llu off=%u restored=%u ok=%u motor=0\n",
        gates,route,slow,fast,cancelled,expired,elapsed,off,restored,pass);
    return pass;
}
static bool
p1_guard_test(void)
{
    return p1_guard_isolated(p1_lift_observe());
}
