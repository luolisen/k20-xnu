#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <stdarg.h>
static uint64_t now;
static unsigned period,duty,speed,fault,calls;
static bool leaving,stuck,in_use,blocked,missing,dirty;
struct raphael_probe_pin {unsigned id;};
static struct {struct raphael_probe_pin gpio[5];bool dirty,fault;unsigned pin,pwm;uint8_t pwm_saved[7];} raphael_motor;
static bool good(void){return ++calls!=fault;}
static uint64_t mach_absolute_time(void){return now;}
static void absolutetime_to_nanoseconds(uint64_t ns,uint64_t *p){*p=ns;}
static void spin_us(unsigned us){now+=1000ull*us;}
static bool p1_gates_off(void){return !blocked && !dirty;}
static bool p1_guard_test(void){return good();}
static bool p1_motor_parked(void){return good();}
static bool p1_route_pwm(void){assert(p1_gates_off());return good();}
static bool raphael_probe_gpio(struct raphael_probe_pin *p,bool high){
    assert((p==raphael_motor.gpio+2 || p==raphael_motor.gpio+4) && !high);return good();
}
static bool raphael_motor_read(unsigned *pin,unsigned reg,uint8_t *v){
    assert(pin==&raphael_motor.pin && p1_gates_off());
    if(reg==0x43){*v=in_use;return good();}
    assert(reg==0x10 && speed && period);now+=3000;
    *v=!stuck && now%period<period*duty/1000;
    return !missing && good();
}
static bool raphael_motor_write(unsigned *pin,unsigned reg,unsigned value){
    assert(p1_gates_off());
    assert((pin==&raphael_motor.pin && reg==0x40 && value==2) ||
           (pin==&raphael_motor.pwm && reg==0x46 && !value));return good();
}
static bool raphael_motor_pwm(unsigned ns){
    assert(p1_gates_off() && (ns==625000 || ns==52083));speed++;
    period=ns==625000?640000:53333;return good();
}
static void raphael_motor_emergency_stop(void){dirty=false;blocked=false;}
static bool raphael_motor_restore(void){assert(p1_gates_off());raphael_motor.dirty=false;return good();}
static bool p1_lift_idle(void){return !raphael_motor.dirty && good();}
static bool p1_lift_observe(void){return good();}
static void say(const char *s,...){(void)s;}
#include "../src/p1-wave.inc"
struct p1_curve {uint64_t gap2;};
struct p1_hall {unsigned sample;};
struct p1_location {bool top;unsigned nearest,q10;};
static unsigned lock_depth,field_problem;
static uint64_t ios_ms(void){return now/1000000;}
static void hakios_p1_se4_enter(void){assert(!lock_depth);lock_depth++;}
static void hakios_p1_se4_leave(void){assert(lock_depth==1);lock_depth--;}
static bool p1_hall_open(struct p1_hall *h){assert(!h->sample && lock_depth);return good();}
static bool p1_hall_close(struct p1_hall *h){(void)h;assert(lock_depth);return good();}
static bool p1_hall_mode(struct p1_hall *h,bool on){(void)h;(void)on;assert(lock_depth);return good();}
static bool p1_hall_sample(struct p1_hall *h,int16_t v[3]){
    now+=10000000;h->sample++;
    v[0]=h->sample%2;v[2]=-500;
    if (field_problem==1)v[0]=0;
    if (field_problem==2 && h->sample==19)v[0]=100;
    if (field_problem==3 && speed)v[0]+=100;
    return good();
}
static bool p1_locate(const struct p1_curve *c,int16_t v[3],struct p1_location *p){
    (void)c;(void)v;p->q10=field_problem==4?600:300;return good();
}
static uint64_t p1_distance2(const int16_t *a,const int16_t *b){int x=*a-*b;return (uint64_t)x*x;}
static bool p1_lift_calibration(struct p1_curve *c){c->gap2=1000000;return good();}
static bool raphael_motor_init(void){return good();}
static unsigned p1_watch_get(void){return 0;}
static unsigned p1_limit_get(void){return 0;}
#include "../src/p1-loopback.inc"
static void reset(void){
    assert(!lock_depth);field_problem=0;period=speed=calls=fault=0;duty=500;now=0;stuck=in_use=blocked=leaving=missing=dirty=false;
}
int main(void) {
    reset();assert(p1_wave_test() && speed==2);
    unsigned count=calls;
    for(unsigned i=1;i<=count;i++) {reset();fault=i;assert(!p1_wave_test() && p1_gates_off());}
    reset();in_use=true;assert(!p1_wave_test() && !speed);
    reset();stuck=true;assert(!p1_wave_test() && speed==1);
    reset();duty=850;assert(!p1_wave_test());
    reset();missing=true;assert(!p1_wave_test());
    reset();leaving=true;assert(!p1_wave_test());
    struct p1_wave w={0};unsigned p=0,d=0;
    assert(!p1_wave_sample(&w,0,2) && p1_wave_sample(&w,1,1) && !p1_wave_sample(&w,1,0));
    assert(!p1_wave_summary(&w,640000,&p,&d) && !p && !d);
    reset();assert(p1_loopback() && speed==2 && !lock_depth);
    unsigned checks=calls;
    for(unsigned i=1;i<=checks;i++) {reset();fault=i;assert(!p1_loopback() && p1_gates_off() && !lock_depth);}
    for(unsigned i=1;i<=4;i++){reset();field_problem=i;assert(!p1_loopback() && p1_gates_off() && !lock_depth);}
    printf("Isolated loopback: %u call failures and four invalid field sequences passed\n",checks);
    printf("GPIO feedback: both periods, %u failed calls, held line, incorrect duty, reserved input, failed status and exit passed\n",count);
}
