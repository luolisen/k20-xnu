/* Hardware-free fault injection into the same supervisor as the kernel. */
#include <stdbool.h>
#include <stdint.h>
#include <assert.h>
#include <stdio.h>
#include <stdarg.h>
#include <string.h>
typedef unsigned vm_offset_t;
typedef struct {void (*f)(void *,void *);void *arg;uint64_t when;bool armed;} timer_call_data_t;
#define NSEC_PER_MSEC 1000000
#define TIMER_CALL_SYS_CRITICAL 7
struct raphael_probe_pin {unsigned base,cfg,io;};
struct p1_hall {unsigned n;};
struct p1_curve {int ready;uint64_t gap2;int16_t row[11][3];};
struct p1_location {unsigned q10, nearest;uint64_t error2;bool home,top;};
static timer_call_data_t *timers[2];
static unsigned nt,mmio[48],calls,fail,leg_count,cut_count,locked,sensor_fail,stall,bad_axis;
static uint64_t now,started,maximum;
static bool leaving,reverse,watch_lost,limit_lost,active,stick,instant;
static int q;
static uint64_t pwm_start;
static bool wake_mode, stuck_high, missing_clock, pwm_on, power_loss;
static uint64_t mach_absolute_time(void){return now;}
static void absolutetime_to_nanoseconds(uint64_t v,uint64_t *out){*out=v*1000;}
static uint64_t p1_distance2(const int16_t x[3],const int16_t y[3]){
    int64_t d=(int64_t)x[0]-y[0];return (uint64_t)(d*d);
}
static char last[400];
static struct {struct raphael_probe_pin gpio[5];unsigned pin,subtype,pwm;uint8_t pwm_saved[7];bool dirty,fault;} raphael_motor;
static const unsigned raphael_motor_pin_regs[]={0x40,0x41,0x42,0x44,0x45,0x46};
static bool good(void){return ++calls!=fail;}
static unsigned rd(unsigned a){assert(a<48);return mmio[a];}
static uint64_t ios_ms(void){return now/1000;}
static bool ml_get_interrupts_enabled(void){return true;}
static void say(const char *s,...) {
    va_list args;va_start(args,s);vsnprintf(last,sizeof(last),s,args);va_end(args);
}
static void timer_call_setup(timer_call_data_t *t,void (*f)(void *,void *),void *x){
    assert(!x && nt<2);t->f=f;timers[nt++]=t;
}
static void clock_interval_to_deadline(unsigned ms,unsigned scale,uint64_t *when){assert(scale==NSEC_PER_MSEC);*when=now+1000*ms;}
static void timer_call_enter1(timer_call_data_t *t,void *arg,uint64_t when,unsigned flags){
    assert(flags==TIMER_CALL_SYS_CRITICAL);t->armed=true;t->arg=arg;t->when=when;
    if (instant && active) {t->armed=false;t->f(NULL,t->arg);}
}
static void timer_call_cancel(timer_call_data_t *t){t->armed=false;}
static void spin_us(unsigned us) {
    while (us) {
        unsigned step=us<50?us:50;now+=step;us-=step;
        for (unsigned i=0;i<nt;i++) {
            timer_call_data_t *t=timers[i];
            if (t->armed && t->when<=now && !(active && (i==0?watch_lost:limit_lost))) {
                t->armed=false;t->f(NULL,t->arg);
            }
        }
    }
}
static void raphael_motor_emergency_stop(void){
    if (!raphael_motor.dirty)return;
    if (active) {
        uint64_t elapsed=now-started;if(elapsed>maximum)maximum=elapsed;
        active=false;cut_count++;
    }
    mmio[24]=mmio[40]=512;mmio[28]=mmio[44]=0;
}
static bool raphael_probe_gpio(struct raphael_probe_pin *p,bool high){
    assert(!active);
    mmio[p->base]=512;mmio[p->base+4]=high?3:0;
    if(p==raphael_motor.gpio+2 && high) {
        assert(locked && rd(44)==3 && !rd(12) && rd(20)==3);
        assert(nt==2 && timers[0]->armed && timers[1]->armed);
        assert(leg_count<2 && rd(36)==(leg_count?3u:0u));leg_count++;
        active=true;started=now;
    }
    spin_us(5);return good();
}
static bool raphael_motor_write(unsigned *p,unsigned reg,unsigned val){
    if (p==&raphael_motor.pin) {assert(!active);return good();}
    assert(p==&raphael_motor.pwm && reg==0x46 && (val==0 || val==128));
    if (val) {
        assert(wake_mode && active && now-started>=1000 && !pwm_on && rd(28) && rd(44));
        pwm_start=now;
    } else assert(!active);
    pwm_on=val!=0;
    return good();
}
static bool raphael_motor_read(unsigned *p,unsigned reg,uint8_t *v){
    if (p==&raphael_motor.pwm) {
        assert(reg==0x46);*v=pwm_on?128:0;
    } else {
        assert(p==&raphael_motor.pin && (reg==0x10 || reg==0x43));
        *v=reg==0x43?0:(stuck_high || (pwm_on && !missing_clock && ((now-pwm_start)/320)%2));
    }
    if (active && power_loss && pwm_on) raphael_motor_emergency_stop();
    spin_us(2);
    return good();
}
static bool raphael_motor_pwm(unsigned ns){
    assert(!active && !rd(28) && !rd(44) && (!locked || ns==625000));pwm_on=true;return good();
}
static bool raphael_motor_restore(void){
    assert(!active && !rd(28) && !rd(44));
    for (unsigned i=0;i<nt;++i)assert(!timers[i]->armed);
    if (!good())return false;
    memset(mmio,0,sizeof(mmio));pwm_on=false;raphael_motor.dirty=false;return true;
}
static bool p1_lift_observe(void){return good();}
static bool p1_lift_calibration(struct p1_curve *c){c->ready=1;c->gap2=1024*1024;c->row[10][0]=380;return good();}
static bool p1_lift_idle(void){return !raphael_motor.dirty && !raphael_motor.fault && good();}
static void hakios_p1_se4_enter(void){assert(!locked);locked++;}
static void hakios_p1_se4_leave(void){assert(locked==1);locked--;}
static bool p1_hall_open(struct p1_hall *h){assert(locked && !active && !h->n);return good();}
static bool p1_hall_mode(struct p1_hall *h,bool on){(void)h;(void)on;assert(locked && !active);return good();}
static bool p1_hall_close(struct p1_hall *h){(void)h;assert(locked && !active);return good();}
static bool p1_hall_sample(struct p1_hall *h,int16_t v[3]){
    assert(locked);h->n++;
    if (h->n==stall) spin_us(100000);else spin_us(10000);
    if (active && !stick && (!wake_mode || pwm_on))q+=(reverse?-1:1)*(rd(36)?-10:10);
    v[0]=h->n==bad_axis?0:q+(h->n%2?1:-1);
    return h->n!=sensor_fail && good();
}
static bool p1_locate(const struct p1_curve *c,int16_t v[3],struct p1_location *p){
    assert(c->ready);p->q10=v[0];p->home=v[0]>300 && v[0]<700;p->nearest=v[0]>512;
    return v[0] && good();
}
#include "../src/p1-lift-gates.inc"
#include "../src/p1-pilot.inc"
static void reset(void) {
    assert(!active && !locked && !p1_limit_get() && !p1_watch_get());
    for (unsigned i=0;i<nt;i++)assert(!timers[i]->armed);
    memset(&raphael_motor,0,sizeof raphael_motor);memset(mmio,0,sizeof mmio);
    for (unsigned i=0;i<5;i++)raphael_motor.gpio[i].base=8*(i+1);
    raphael_motor.subtype=11;p1_pilot_attempted=false;leaving=reverse=watch_lost=limit_lost=stick=instant=false;
    wake_mode=stuck_high=missing_clock=pwm_on=power_loss=false;
    q=507;calls=fail=leg_count=stall=cut_count=sensor_fail=bad_axis=0;now=maximum=started=0;
}
static void check_failed(void){
    assert(!p1_pilot_test() && !active && !locked && cut_count==leg_count && maximum<=48000);
    assert(!mmio[28] && !mmio[44]);
}
static void wake_reset(void){reset();wake_mode=true;q=380;}
static bool run_wake(void){
    struct p1_wake_trace w={0};
    bool ok=p1_pilot_run(&w);
    assert(!active && !locked && cut_count==leg_count && maximum<=48000);
    assert(!mmio[28] && !mmio[44]);
    if (ok) {
        assert(w.checked==32 && w.span && w.span<=20 && w.cleanup && w.used==32);
        assert(q==380 && leg_count==2 && cut_count==2 && !pwm_on);
        for(unsigned j=0;j<2;j++)
            assert(w.low[j] && w.quiet[j] && w.pulse[j] && w.rises[j]==2 && w.falls[j]==1 &&
                w.power_us[j]>=1000 && w.sleep_us[j]>=1000 && w.after[j]);
    }
    return ok;
}
static void test_wake(void){
    wake_reset();assert(run_wake());unsigned count=calls;
    assert(!run_wake() && leg_count==2);
    for(unsigned i=1;i<=count;i++){wake_reset();fail=i;assert(!run_wake());}
    for(unsigned i=1;i<=64;i++){
        wake_reset();sensor_fail=i;assert(!run_wake());
        wake_reset();bad_axis=i;assert(!run_wake());
        wake_reset();stall=i;
        if (i!=1 && i!=33)assert(!run_wake());
    }
    wake_reset();stuck_high=true;assert(!run_wake() && !leg_count);
    wake_reset();missing_clock=true;assert(!run_wake() && leg_count==1 && maximum<=4000);
    wake_reset();power_loss=true;assert(!run_wake() && leg_count==1);
    wake_reset();q=460;assert(!run_wake() && !leg_count);
    wake_reset();q=310;assert(!run_wake() && !leg_count);
    wake_reset();q=507;assert(!run_wake() && !leg_count);
    wake_reset();reverse=true;assert(!run_wake() && leg_count==1);
    wake_reset();stick=true;assert(!run_wake() && leg_count==1 && strstr(last,"trip=6 "));
    wake_reset();stall=41;watch_lost=true;assert(!run_wake() && maximum>=46000);
    wake_reset();stall=41;limit_lost=true;assert(!run_wake() && maximum<=20000);
    wake_reset();instant=true;assert(!run_wake());
    wake_reset();leaving=true;assert(!run_wake() && !leg_count);
    printf("Sequenced pilot: %u injected call faults, 64 invalid axes, 64 lost conversions, 62 delays, gate and timing checks passed\n",count);
}
int main(void) {
    test_wake();
    reset();assert(p1_pilot_test());assert(q==507 && leg_count==2 && cut_count==2 && maximum<=41000);
    unsigned n=calls;
    assert(strstr(last,"ok=1 motor=1") && !p1_pilot_test() && leg_count==2);
    for(unsigned i=1;i<=n;i++){reset();fail=i;check_failed();}
    for(unsigned i=1;i<=32;i++){
        reset();sensor_fail=i;check_failed();
        reset();bad_axis=i;check_failed();
        reset();stall=i;
        if(i==1)assert(p1_pilot_test());else check_failed();
    }
    reset();reverse=true;check_failed();assert(leg_count==1);
    reset();stick=true;check_failed();assert(leg_count==1 && strstr(last,"trip=6 "));
    reset();stall=9;watch_lost=true;check_failed();assert(maximum>=46000);
    reset();stall=9;limit_lost=true;check_failed();assert(maximum<=20000);
    reset();instant=true;check_failed();assert(leg_count==1);
    reset();leaving=true;check_failed();assert(!leg_count);
    reset();assert(p1_pilot_test());uint32_t old=p1_limit_seq;
    reset();raphael_motor.dirty=true;raphael_motor_emergency_stop();assert(p1_limit_begin(48));
    p1_limit_cut(NULL,(void *)(uintptr_t)old);assert(p1_limit_get()==p1_limit_seq && p1_limit_end(false));
    printf("Pilot supervisor: %u call faults, 96 sample faults/delays, no motion, reverse, stale callback, each independent cutoff and successful round trip passed\n",n);
}
