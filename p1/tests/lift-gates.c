#include <stdbool.h>
#include <stdint.h>
#include <assert.h>
#include <stdio.h>
#include <string.h>
typedef unsigned vm_offset_t;
typedef struct {void (*f)(void *,void *);void *arg;uint64_t when;} timer_call_data_t;
#define NSEC_PER_MSEC 1000000
#define TIMER_CALL_SYS_CRITICAL 7
static uint64_t now;
static timer_call_data_t *queued;
static bool no_irq,leaving,lost_clock;
static unsigned mmio[48],calls,fail,stops,pulses,routed,safe_restore;
static unsigned rd(unsigned a){assert(a<48);return mmio[a];}
static uint64_t ios_ms(void){return now/1000;}
static bool ml_get_interrupts_enabled(void){return !no_irq;}
static void say(const char *msg,...){(void)msg;}
static void timer_call_setup(timer_call_data_t *t,void (*f)(void *,void *),void *x){assert(!x);t->f=f;}
static void clock_interval_to_deadline(unsigned ms,unsigned scale,uint64_t *when){assert(scale==NSEC_PER_MSEC);*when=now+ms*1000;}
static void timer_call_enter1(timer_call_data_t *t,void *arg,uint64_t when,unsigned flags){
    assert(flags==TIMER_CALL_SYS_CRITICAL); t->arg=arg;t->when=when;queued=t;
}
static void timer_call_cancel(timer_call_data_t *t){assert(!queued || queued==t);queued=NULL;}
static void spin_us(unsigned n) {
    now+=n;
    if (!lost_clock && queued && now>=queued->when) {
        timer_call_data_t *t=queued;queued=NULL;t->f(NULL,t->arg);
    }
}
struct raphael_probe_pin {unsigned base,cfg,io;};
static struct {struct raphael_probe_pin gpio[5]; unsigned pin,subtype;bool dirty,fault;} raphael_motor;
static const unsigned raphael_motor_pin_regs[]={0x40,0x41,0x42,0x44,0x45,0x46};
static bool p1_lift_observe(void){return ++calls!=fail;}
static bool p1_lift_idle(void){return !raphael_motor.dirty && !raphael_motor.fault && ++calls!=fail;}
static void raphael_motor_emergency_stop(void){
    if (!raphael_motor.dirty)return;
    stops++;
    for (unsigned i=2;i<=4;i+=2) {
        unsigned a=raphael_motor.gpio[i].base;
        mmio[a]=512;mmio[a+4]=0;
    }
}
static bool raphael_probe_gpio(struct raphael_probe_pin *p,bool high){
    assert(!high && (p==raphael_motor.gpio+2 || p==raphael_motor.gpio+4));
    mmio[p->base]=512;mmio[p->base+4]=0;return ++calls!=fail;
}
static bool isolated(void){return rd(24)==512 && !rd(28) && rd(40)==512 && !rd(44);}
static bool raphael_motor_write(unsigned *pin,unsigned reg,unsigned value){
    const unsigned want[]={1,1,5,2,3,128};
    assert(isolated() && pin==&raphael_motor.pin && routed<6 && reg==raphael_motor_pin_regs[routed] && value==want[routed]);
    routed++;return ++calls!=fail;
}
static bool raphael_motor_pwm(unsigned period){
    assert(isolated() && routed==6 && period==(!pulses?625000:52083));pulses++;return ++calls!=fail;
}
static bool raphael_motor_restore(void){
    assert(isolated() && !queued);safe_restore++;if (++calls==fail)return false;
    raphael_motor.dirty=false;return true;
}
#include "../src/p1-lift-gates.inc"
static void reset(void){
    assert(!queued && !p1_watch_get());
    memset(&raphael_motor,0,sizeof raphael_motor);memset(mmio,0,sizeof mmio);
    for (unsigned i=0;i<5;i++){raphael_motor.gpio[i].base=8*(i+1);}
    raphael_motor.subtype=11;
    no_irq=leaving=lost_clock=false;now=0;calls=fail=stops=pulses=routed=safe_restore=0;
}
int main(void){
    reset();assert(p1_guard_test() && pulses==2 && stops>=3 && safe_restore==1 && now==20000);
    unsigned n=calls;
    for (unsigned f=1;f<=n;f++) {
        reset();fail=f;assert(!p1_guard_test());assert(!raphael_motor.dirty || isolated());
    }
    reset();lost_clock=true;assert(!p1_guard_test() && safe_restore && !queued);
    reset();no_irq=true;assert(!p1_guard_test() && !routed);
    reset();leaving=true;assert(!p1_guard_test() && !routed);
    for (unsigned i=0;i<5;i++){
        reset();raphael_motor.gpio[i].io=2;assert(!p1_guard_test() && !routed);
        reset();raphael_motor.gpio[i].cfg=512;assert(!p1_guard_test() && !routed);
    }
    reset();raphael_motor.dirty=true;assert(p1_watch_arm(25));uint32_t stamp=p1_watch_seq;
    assert(p1_watch_arm(20));p1_cutoff(NULL,(void *)(uintptr_t)stamp);assert(!stops);
    mmio[28]=mmio[44]=2;spin_us(20000);assert(isolated() && stops==1 && !p1_watch_arm(30));
    assert(p1_watch_finish(true));p1_cutoff(NULL,(void *)(uintptr_t)p1_watch_seq);assert(stops==2);
    reset();assert(!p1_watch_arm(20));raphael_motor.dirty=true;assert(!p1_watch_arm(0) && !p1_watch_arm(31));
    printf("Gated actuator: %u injected faults, 10 busy pins, missing interrupt, late and stale callbacks, and both emergency outputs passed\n",n);
}
