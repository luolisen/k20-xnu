/* Host simulation. Real handset curve, synthetic timing, motion, IRQs and
 * MMIO. Exercise the same travel supervisor, with no USB or live device. */
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <assert.h>
#include <string.h>
#include <stdarg.h>
#include "../src/p1-position.h"
#include "../src/p1-travel.h"
typedef unsigned vm_offset_t;
struct pin {unsigned base;};
struct p1_hall {struct pin pin[2];};
struct p1_oem_rate {unsigned rate;};
struct p1_oem_clock {struct p1_oem_rate rate[2];};
struct raphael_front_shot {bool retain;};
static struct {bool dirty,fault;struct pin gpio[5];unsigned pin;} raphael_motor;
static bool leaving,raphael_preview_ready,raphael_preview_fault,raphael_session_active,raphael_session_copying;
static bool front_active,front_copying,ios_open,p1_limit_ready,on[5],pwm,opened;
static int raphael_preview_lock,p1_limit_timer;
static unsigned p1_limit_seq,p1_limit_state,watch_state;
#define P1_TRIPPED (~1u)
#define NSEC_PER_MSEC 1000000u
#define TIMER_CALL_SYS_CRITICAL 1
static uint64_t now,hard_end,watch_end,pwm_start,leg_start,max_leg,irq_at;
static unsigned calls,fail,shots,legs,cut,quiet_count,move_count,lease,preview,fail_conv;
static unsigned last_position,current_rate;
static bool no_edge,stuck,backwards,lose_watch,lose_hard,skip_irq,shot_error,post_fault,clock_fault,ram_guard;
static struct p1_curve actual;
static bool resuming,from_top,wrong_start,bad_second;
static int16_t observed_top[8][3];
static unsigned top_start;
static int16_t origin[8][3];
static bool good(void){return ++calls!=fail;}
static uint64_t mach_absolute_time(void){return now;}
static uint64_t p1_wake_us(uint64_t start){return now-start;}
static uint64_t ios_ms(void){return now/1000;}
static bool ml_get_interrupts_enabled(void){return true;}
static void say(const char *fmt,...){(void)fmt;assert(!on[2] && !on[4]);}
static void raphael_motor_emergency_stop(void){
    if (on[2] && on[4]) {
        cut++;
        uint64_t elapsed=now-leg_start;
        if (elapsed>max_leg) max_leg=elapsed;
    }
    on[2]=on[4]=false;
}
static void p1_limit_cut(void *p,void *arg){
    (void)p;
    if ((uintptr_t)arg==p1_limit_state) {raphael_motor_emergency_stop();p1_limit_state=P1_TRIPPED;}
}
static void spin_us(unsigned us){
    while(us){
        unsigned step=us>25?25:us;now+=step;us-=step;
        if (p1_limit_state && p1_limit_state!=P1_TRIPPED && !lose_hard && now>=hard_end)
            p1_limit_cut(NULL,(void *)(uintptr_t)p1_limit_seq);
        if (watch_state && watch_state!=P1_TRIPPED && !lose_watch && now>=watch_end){
            raphael_motor_emergency_stop();watch_state=P1_TRIPPED;
        }
    }
}
static bool PE_parse_boot_argn(const char *name,uint32_t *v,unsigned size){
    assert(size==4);
    if (!strcmp(name,"cam_hall")) *v=from_top?14:resuming?13:12;
    else if (!strcmp(name,"adsp")) *v=0;
    else if (!strcmp(name,"p1_from_top")) {*v=1;return from_top && ram_guard;}
    else if (!strcmp(name,"p1_retract")) {*v=143;return resuming && ram_guard;}
    else if (!strcmp(name,"p1_cycle")) {*v=1;return !resuming && !from_top && ram_guard;}
    else return false;
    return ram_guard;
}
static bool p1_oem_bound(void){return ram_guard;}
static unsigned p1_limit_get(void){return p1_limit_state;}
static unsigned p1_watch_get(void){return watch_state;}
static bool p1_gates_off(void){return !on[2] && !on[4];}
static bool p1_wake_low(void){return !pwm && good();}
static bool p1_pin_level(unsigned i,bool v){return on[i]==v;}
static void clock_interval_to_deadline(unsigned ms,unsigned scale,uint64_t *deadline){
    assert(scale==NSEC_PER_MSEC && (from_top?ms==827:resuming?ms==174:ms==822 || ms==827));*deadline=now+ms*1000;
}
static void timer_call_enter1(int *t,void *arg,uint64_t end,unsigned flags){
    assert(t==&p1_limit_timer && (uintptr_t)arg==p1_limit_seq && flags==1);hard_end=end;
}
static bool p1_watch_arm(unsigned ms){
    assert(ms==20);if (watch_state==P1_TRIPPED)return false;
    watch_state=1;watch_end=now+ms*1000;return true;
}
static bool p1_pilot_alive(void){return !leaving && p1_limit_state==p1_limit_seq && watch_state==1;}
static bool p1_watch_finish(bool expiry){
    assert(!expiry && p1_gates_off());bool ok=watch_state==1;watch_state=0;return ok;
}
static bool p1_limit_end(bool expiry){
    assert(p1_gates_off());bool ok=p1_limit_state==(expiry?P1_TRIPPED:p1_limit_seq);p1_limit_state=0;return ok;
}
static bool raphael_probe_gpio(struct pin *p,bool value){
    unsigned i=(unsigned)(p-raphael_motor.gpio);
    assert(i==2 || i==3 || i==4);
    if (i==3) assert(p1_gates_off());
    if (i==2 || i==4) assert(p1_pilot_alive() && !pwm && value && !on[2] && (!on[4] || i==2));
    if (i==2) {assert(lease && opened && on[4] && on[3]==(resuming || from_top || legs!=0));leg_start=now;legs++;}
    on[i]=value;spin_us(5);return good();
}
static bool p1_oem_prepare(struct p1_curve *c,struct p1_oem_clock *clk,bool resume){
    assert(resume==(resuming || from_top));
    assert(preview && !lease);*c=actual;clk->rate[1].rate=1;on[1]=true;
    raphael_motor.dirty=true;p1_limit_ready=true;return good();
}
static bool p1_oem_release(void){
    assert(p1_gates_off() && !p1_limit_state && !watch_state && !opened && !lease);
    raphael_motor.dirty=false;pwm=false;return good();
}
static bool p1_oem_apply(const struct p1_oem_rate *rate,bool enable){
    assert(p1_pilot_alive() && on[2] && on[4] && enable!=pwm);
    if (enable) {assert(!rate->rate && now>=leg_start+1000);pwm_start=now;}
    else if (rate->rate) assert(now>=leg_start+50000 && now<leg_start+52500);
    else assert(now>=leg_start+(on[3]?775000:770000));
    pwm=true;current_rate=rate->rate;spin_us(85);return good();
}
static bool p1_oem_disable(void){assert(p1_gates_off());pwm=false;spin_us(1550);return good();}
static bool raphael_motor_read(unsigned *p,unsigned reg,uint8_t *v){
    assert(p==&raphael_motor.pin && reg==0x10 && pwm && !current_rate);
    *v=no_edge?0:((now-pwm_start)/320)%2;spin_us(5);return good();
}
static unsigned rd(unsigned addr){assert(addr==12 && opened);return skip_irq || now<irq_at;}
static void hakios_p1_se4_enter(void){assert(!lease);lease++;}
static void hakios_p1_se4_leave(void){assert(lease && !opened);lease--;}
static void lck_mtx_lock(int *m){assert(m==&raphael_preview_lock && !preview);preview++;}
static void lck_mtx_unlock(int *m){assert(m==&raphael_preview_lock && preview);preview--;}
static bool p1_hall_open(struct p1_hall *h){
    assert(!opened && lease && p1_gates_off());h->pin[1].base=8;opened=true;return good();
}
static bool p1_hall_close(struct p1_hall *h){
    (void)h;assert(lease && p1_gates_off());opened=false;return good();
}
static bool p1_hall_mode(struct p1_hall *h,bool run){
    (void)h;(void)run;assert(lease && opened && p1_gates_off());return good();
}
static void position(unsigned q,int16_t v[3],unsigned n){
    assert(q<=9216);
    unsigned j=q>>10,t=q&1023;
    for (unsigned k=0;k<3;k++) {
        int a=actual.row[j][k],b=j<9?actual.row[j+1][k]:a;
        v[k]=(int16_t)(a+(b-a)*(int)t/1024+(from_top?0:actual.row[10][k]-actual.row[0][k])+(int)(n%3)-1);
    }
}
static bool p1_hall_sample(struct p1_hall *h,int16_t v[3]){
    (void)h;assert(opened && !pwm && p1_gates_off());spin_us(10000);
    if (from_top && !legs && !wrong_start && (!bad_second || quiet_count<32))
        memcpy(v,observed_top[(quiet_count++)%8],6);
    else if (resuming && !legs && !wrong_start) memcpy(v,origin[(quiet_count++)%8],6);
    else position(last_position,v,++quiet_count);
    irq_at=now+10000;
    if (post_fault && legs) v[2]=0;
    return good();
}
static bool p1_hall_convert(struct p1_hall *h,int16_t v[3]){
    (void)h;assert(opened && pwm);move_count++;
    if (move_count==fail_conv) {spin_us(900000);return false;}
    unsigned us=(unsigned)(now-leg_start);
    unsigned high=on[3]?725000:720000;
    unsigned q=us<50000?us/1000:us>=50000+high?9216:50+(unsigned)((us-50000)*9166ull/high);
    if (stuck)q=0;
    if (backwards && move_count==24)q-=400;
    if (clock_fault && move_count==5)spin_us(6000);
    if (on[3])q=9216-q;
    if (resuming) {
        assert(on[3] && legs==1 && shots==0);
        unsigned t=(stuck || us<50000)?0:us>=130000?80000:us-50000;
        for (unsigned k=0;k<3;k++) v[k]=origin[0][k]+((int)actual.row[10][k]-origin[0][k])*(int)t/80000;
        last_position=0;irq_at+=10000;spin_us(680);return good();
    }
    if (from_top) {
        assert(on[3] && legs==1 && shots==0 && quiet_count==40);
        q=(unsigned)(q*(uint64_t)top_start/9216);
    }
    last_position=q;
    position(q,v,move_count);irq_at+=10000;spin_us(680);return good();
}
static bool raphael_front_shot_run(void){return true;}
static bool raphael_camera_front_probe(bool (*op)(void),struct raphael_front_shot *s,bool *keep){
    assert(p1_gates_off() && !opened && !lease && last_position==9216 && !*keep && s);
    shots++;spin_us(380000);return op() && !shot_error;
}
#include "../src/p1-travel.inc"
static void reset(void){
    assert(!opened && !lease && !preview && !watch_state && !p1_limit_state && p1_gates_off());
    from_top=bad_second=resuming=wrong_start=false;
    memset(&p1_travel_once,0,sizeof(p1_travel_once));memset(&raphael_motor,0,sizeof(raphael_motor));
    memset(on,0,sizeof(on));max_leg=0;now=1000000;
    calls=fail=shots=legs=cut=quiet_count=move_count=fail_conv=last_position=0;
    pwm=leaving=no_edge=stuck=backwards=lose_watch=lose_hard=skip_irq=shot_error=post_fault=clock_fault=false;
    ram_guard=raphael_preview_ready=true;raphael_preview_fault=false;
}
static bool cycle(void){
    bool ok=p1_oem_roundtrip();
    assert(!watch_state && !p1_limit_state && p1_gates_off() && !pwm && !lease && !preview);
    assert(legs==cut && legs<=2 && shots<=1 && max_leg<=827000);
    return ok;
}
int main(void){
    uint8_t packet[78];assert(fread(packet,1,sizeof(packet),stdin)==78 && p1_curve_read(&actual,packet,78));
    assert(fread(origin,1,sizeof(origin),stdin)==sizeof(origin));
    assert(fread(observed_top,1,sizeof(observed_top),stdin)==sizeof(observed_top));
    for(unsigned i=0;i<8;i++){
        struct p1_travel_position p={0};
        assert(p1_front_position(&actual,false,observed_top[i],&p) && p.top && !p.bottom);
        top_start+=p.q;
    }
    top_start=(top_start+4)/8;
    reset();from_top=true;assert(p1_oem_from_top_once() && legs==1 && !shots && cut==1 && p1_travel_once.park);
    assert(!p1_travel_once.leg[0].requested && p1_travel_once.leg[1].policy.down && max_leg>=825000 && max_leg<=827000);
    assert(!p1_oem_from_top_once() && !p1_oem_retract_once() && !p1_oem_roundtrip() && legs==1);
    unsigned top_faults=calls;
    for(unsigned i=1;i<=top_faults;i++){
        reset();from_top=true;fail=i;assert(!p1_oem_from_top_once());
        assert(legs<=1 && legs==cut && max_leg<=827000 && !shots && !pwm && p1_gates_off());
        assert(!p1_oem_from_top_once() && !p1_travel_once.leg[0].requested);
    }
    reset();from_top=true;wrong_start=true;assert(!p1_oem_from_top_once() && !legs);
    reset();from_top=true;bad_second=true;assert(!p1_oem_from_top_once() && !legs);
    reset();from_top=true;ram_guard=false;assert(!p1_oem_from_top_once() && !legs);
    reset();from_top=true;stuck=true;assert(!p1_oem_from_top_once() && legs==1 && cut==1 && max_leg<112000);
    reset();from_top=true;fail_conv=2;lose_watch=true;assert(!p1_oem_from_top_once() && max_leg<=827000 && legs==1);
    reset();from_top=true;fail_conv=2;lose_hard=true;assert(!p1_oem_from_top_once() && max_leg<=40000 && legs==1);
    printf("From top: trial 166 origin, %u fault injections, changed origin, stall and timer failures checked\n",top_faults);
    for(unsigned i=0;i<8;i++) assert(p1_return_origin(&actual,origin[i]));
    assert(!p1_return_origin(&actual,actual.row[0]) && !p1_return_origin(&actual,actual.row[9]) &&
           !p1_return_origin(&actual,actual.row[10]));
    reset();resuming=true;assert(p1_oem_retract_once() && legs==1 && !shots && cut==1 && p1_travel_once.park);
    assert(!p1_oem_retract_once() && !p1_oem_roundtrip() && legs==1);
    unsigned retries=calls;
    for (unsigned i=1;i<=retries;i++){
        reset();resuming=true;fail=i;assert(!p1_oem_retract_once());
        assert(legs<=1 && cut==legs && max_leg<=174000 && !shots && !pwm && p1_gates_off());
    }
    reset();resuming=true;stuck=true;assert(!p1_oem_retract_once() && legs==1 && cut==1 && max_leg<112000);
    reset();resuming=true;wrong_start=true;assert(!p1_oem_retract_once() && !legs);
    reset();resuming=true;fail_conv=2;lose_watch=true;assert(!p1_oem_retract_once() && max_leg<=174000 && legs==1);
    reset();resuming=true;fail_conv=2;lose_hard=true;assert(!p1_oem_retract_once() && max_leg<=40000 && legs==1);
    printf("Interrupted return: trial 143 origin, %u fault injections, already down, stalled, timers and repeat rejected\n",retries);
    reset();assert(cycle());unsigned count=calls;
    assert(p1_travel_once.top && p1_travel_once.park && p1_travel_once.shot && legs==2 && shots==1);
    assert(!cycle() && legs==2);
    for(unsigned i=1;i<=count;i++){reset();fail=i;assert(!cycle());}
    reset();ram_guard=false;assert(!cycle() && !legs);
    reset();leaving=true;assert(!cycle() && !legs);
    reset();no_edge=true;assert(!cycle() && legs==1 && max_leg<=5200);
    reset();stuck=true;assert(!cycle() && legs==1 && max_leg<=112000 && p1_travel_once.leg[0].policy.fault==P1_T_STALL);
    reset();backwards=true;assert(!cycle() && legs==1 && p1_travel_once.leg[0].policy.fault==P1_T_DIRECTION);
    reset();skip_irq=true;assert(!cycle() && legs==1 && max_leg<=20000);
    reset();post_fault=true;assert(!cycle() && shots==0);
    reset();shot_error=true;assert(cycle() && !p1_travel_once.shot && p1_travel_once.park);
    reset();clock_fault=true;assert(!cycle());
    reset();fail_conv=1;lose_watch=true;assert(!cycle() && legs==1 && max_leg>=820000 && max_leg<=822000);
    reset();fail_conv=1;lose_hard=true;assert(!cycle() && max_leg<=20000);
    for (unsigned i=1;i<=160;i++){reset();fail_conv=i;assert(!cycle());}
    printf("OEM motion simulation: %u operation faults, 160 stalled reads, both timers, reversal and retraction after failed shot passed\n",count);
}
