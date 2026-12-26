/* One opt-in, supervised Xiaomi rise / sensor / retract cycle. Only this
 * run may command the actuator. Diagnostic storage and all quiet checks
 * precede power. During travel the AP uses no allocation or logging. */
#include "p1-travel.h"
#include "p1-front-position.h"
struct p1_travel_leg {
    struct p1_travel_policy policy;
    struct { uint32_t us; int16_t v[3]; uint16_t q; } sample[96];
    unsigned ms_us,phase_us[3],power_us,wake_us,edges,after_q,after_span,after_n,saved;
    bool requested,pwm,off,closed,endpoint,restored,timeout_cut;
};
struct p1_travel {
    struct p1_curve curve;
    struct p1_oem_clock clock;
    int16_t parked[3],checks[4][32][3];
    unsigned check_n[4];
    struct p1_travel_leg leg[2];
    unsigned pre_span,pre_n,top_q;
    bool tried,top,park,shot,retained,power_clean,resume,preview;
};
static struct p1_travel p1_travel_once;

/* The same static, generation-tagged timer already exercised without power.
 * The old short-stroke API is unchanged. There is no adjustable duration. */
static bool
p1_travel_arm(bool down,bool resume)
{
    if (!p1_limit_ready || p1_limit_get() || p1_watch_get() || leaving ||
        !ml_get_interrupts_enabled() || !raphael_motor.dirty || !p1_gates_off() ||
        p1_limit_seq>=P1_TRIPPED-1) return false;
    uint64_t deadline=0;
    /* Includes the power supply wait before nSLEEP. Worker also stops at
     * the exact OEM deadline measured from nSLEEP, without any renewal. */
    if (resume && !down) return false;
    clock_interval_to_deadline(resume?174:(down?827:822),NSEC_PER_MSEC,&deadline);
    uint32_t token=++p1_limit_seq;
    if (!__sync_bool_compare_and_swap(&p1_limit_state,0,token)) return false;
    timer_call_enter1(&p1_limit_timer,(void *)(uintptr_t)token,deadline,TIMER_CALL_SYS_CRITICAL);
    return p1_limit_get()==token && p1_watch_arm(20);
}

static bool
p1_travel_quiet(struct p1_travel *t,struct p1_hall *h,unsigned kind,unsigned group,unsigned count,
                unsigned *span,unsigned *seen,unsigned *q)
{
    int16_t first[3]={0};int64_t sum[3]={0};
    if (group>=4 || !count || count>32 || kind>3 || t->check_n[group]) return false;
    bool all_at_home=true;
    uint64_t last=0;
    unsigned low=~0u,high=0,total=0,changes=0;
    for (unsigned i=0;i<count;i++) {
        int16_t v[3]={0};
        struct p1_location p={0};
        struct p1_travel_position pos={0};
        if (leaving || !ml_get_interrupts_enabled() || !p1_gates_off() ||
            p1_limit_get() || p1_watch_get() || !p1_wake_low() || !p1_hall_sample(h,v)) return false;
        memcpy(t->checks[group][i],v,sizeof(v));t->check_n[group]++;
        uint64_t now=ios_ms();
        if (last && (now<last+5 || now-last>16)) return false;
        last=now;
        if (!i) memcpy(first,v,sizeof(first));
        uint64_t d=p1_distance2(first,v);
        if (d*1024>=t->curve.gap2) return false;
        if (d) changes++;
        unsigned current;
        if (t->preview) {
            if (kind>2 || !p1_front_position(&t->curve,kind==2,v,&pos) ||
                !p1_front_near(v,first)) return false;
            if (kind==1 ? !pos.top : !pos.bottom) all_at_home=false;
            current=pos.q;
        } else if (!kind) {
            if (!p1_locate(&t->curve,v,&p) || !p.home || p.top || p.nearest || p.q10<256 ||
                p.q10>=512 || p1_distance2(t->curve.row[10],v)*256>=t->curve.gap2) return false;
            current=p.q10;
        } else {
            if (kind==1) {
                if (!p1_travel_point(&t->curve,t->parked,v,&pos) || !pos.top) return false;
            } else {
                if (!p1_return_point(&t->curve,t->parked,v,&pos)) return false;
                if (kind==3 && (!t->resume || !p1_return_origin(&t->curve,v) || pos.bottom)) return false;
                if (kind==2 && !pos.bottom) all_at_home=false;
            }
            current=pos.q;
        }
        for (unsigned k=0;k<3;k++) sum[k]+=v[k];
        if (current<low) low=current;
        if (current>high) high=current;
        total+=current;(*seen)++;*span=high-low;
        if (*span>24) return false;
    }
    if (!changes || !p1_gates_off() || !p1_wake_low()) return false;
    if (!kind) {
        for (unsigned k=0;k<3;k++)
            t->parked[k]=(int16_t)((sum[k]+(sum[k]<0?-(int)count/2:(int)count/2))/(int)count);
    }
    *q=(total+count/2)/count;
    return all_at_home;
}

static bool
p1_travel_start(struct p1_travel *t,struct p1_travel_leg *leg,uint64_t *started)
{
    struct p1_travel_policy *s=&leg->policy;
    if (!p1_gates_off() || leaving || !p1_wake_low() || !p1_pin_level(0,false) ||
        !p1_pin_level(1,true) || !raphael_probe_gpio(&raphael_motor.gpio[3],s->down) ||
        !p1_pin_level(3,s->down) || !p1_travel_arm(s->down,t->resume) || !p1_pilot_alive())
        return p1_travel_fail(s,P1_T_GATES);
    if (!raphael_probe_gpio(&raphael_motor.gpio[4],true) || !p1_pin_level(4,true) ||
        !p1_pin_level(2,false)) return p1_travel_fail(s,P1_T_POWER);
    uint64_t power=mach_absolute_time();
    spin_us(1100);
    leg->power_us=(unsigned)p1_wake_us(power);
    if (leg->power_us<1000 || leg->power_us>1600 || !p1_wake_low() || !p1_pin_level(2,false) ||
        !p1_pin_level(4,true) || !p1_pilot_alive()) return p1_travel_fail(s,P1_T_POWER);
    leg->requested=true;*started=mach_absolute_time();
    if (!raphael_probe_gpio(&raphael_motor.gpio[2],true) || !p1_pin_level(2,true) ||
        !p1_pin_level(4,true)) return p1_travel_fail(s,P1_T_GATES);
    uint64_t wake=mach_absolute_time();
    spin_us(1100);
    leg->wake_us=(unsigned)p1_wake_us(wake);
    if (leg->wake_us<1000 || leg->wake_us>1600 || !p1_wake_low() || !p1_pilot_alive() ||
        !p1_pin_level(2,true) || !p1_pin_level(4,true) || !p1_pin_level(3,s->down))
        return p1_travel_fail(s,P1_T_GATES);
    if (!p1_oem_apply(&t->clock.rate[0],true) || !p1_pilot_alive()) return p1_travel_fail(s,P1_T_STEP);
    leg->pwm=true;
    leg->phase_us[0]=(unsigned)p1_wake_us(*started);
    unsigned level=0;
    for (unsigned i=0;i<200 && leg->edges<3;i++) {
        uint8_t b=0;
        if (p1_wake_us(*started)>5000 || !p1_pilot_alive() ||
            !raphael_motor_read(&raphael_motor.pin,0x10,&b)) return p1_travel_fail(s,P1_T_STEP);
        if ((b&1)!=level) {level=b&1;leg->edges++;}
        spin_us(15);
    }
    if (leg->edges<3) return p1_travel_fail(s,P1_T_STEP);
    return true;
}

static bool
p1_travel_drive(struct p1_travel *t,struct p1_travel_leg *leg,struct p1_hall *h)
{
    struct p1_travel_policy *s=&leg->policy;
    uint64_t start=0;
    bool edge=false;
    unsigned stage=0;
    bool started=p1_travel_start(t,leg,&start);
    vm_offset_t irq=h->pin[1].base+4;
    while (started && !s->fault) {
        uint64_t us=p1_wake_us(start);
        if (us>=s->end_us || s->settled_limit) break;
        if (!p1_pilot_alive() || !p1_pin_level(2,true) || !p1_pin_level(4,true) ||
            !p1_pin_level(3,s->down)) {
            p1_travel_fail(s,leaving?P1_T_CANCEL:P1_T_TIMEOUT);break;
        }
        if (stage<2 && us>=(stage?s->brake_us:s->high_start)) {
            unsigned due=stage?s->brake_us:s->high_start;
            stage++;
            if (us>due+2500 || !p1_oem_apply(&t->clock.rate[stage==1],false) || !p1_pilot_alive()) {
                p1_travel_fail(s,P1_T_STEP);break;
            }
            leg->phase_us[stage]=(unsigned)p1_wake_us(start);
            continue;
        }
        if (rd(irq)&1) edge=true;
        else if (edge) {
            edge=false;
            int16_t v[3]={0};struct p1_travel_position pos={0};
            if (!p1_hall_convert(h,v)) {p1_travel_fail(s,P1_T_SENSOR);break;}
            uint64_t now=p1_wake_us(start);
            if (now>=s->end_us) break;
            if (leg->saved>=96) {p1_travel_fail(s,P1_T_LIMIT);break;}
            unsigned i=leg->saved++;
            leg->sample[i].us=(unsigned)now;
            memcpy(leg->sample[i].v,v,sizeof(v));
            bool located=t->preview?p1_front_position(&t->curve,s->down,v,&pos):
                s->down?p1_return_point(&t->curve,t->parked,v,&pos):
                p1_travel_point(&t->curve,t->parked,v,&pos);
            if (!located) {p1_travel_fail(s,P1_T_FIELD);break;}
            leg->sample[i].q=(uint16_t)pos.q;
            if (!p1_travel_feed(s,&pos,(unsigned)now) || s->settled_limit) break;
            if (t->resume && pos.bottom) {s->settled_limit=true;break;}
            if (!p1_pilot_alive() || !p1_watch_arm(20)) {p1_travel_fail(s,P1_T_TIMEOUT);break;}
        }
        spin_us(25);
    }
    raphael_motor_emergency_stop();
    if (start) leg->ms_us=(unsigned)p1_wake_us(start);
    bool watch=p1_watch_finish(false);
    leg->timeout_cut=p1_limit_get()>=P1_TRIPPED;
    bool end=p1_limit_end(leg->timeout_cut);
    leg->off=p1_gates_off();
    leg->closed=leg->off && p1_oem_disable();
    if (!watch || !end || !leg->closed || leg->ms_us>s->end_us+2500 ||
        (leg->timeout_cut && leg->ms_us<s->end_us))
        p1_travel_fail(s,P1_T_TIMEOUT);
    if (!s->fault && ((!s->settled_limit && (stage!=2 || leg->ms_us<s->end_us)) ||
         s->n<2 || leg->ms_us>s->last_us+18000))
        p1_travel_fail(s,P1_T_TIMING);
    return !s->fault;
}

static bool
p1_travel_finish_hall(struct p1_hall *h,bool open)
{
    bool down=open && p1_hall_mode(h,false);
    bool clean=p1_hall_close(h);
    return down && clean && p1_gates_off() && p1_wake_low();
}

static bool
p1_travel_leg_run(struct p1_travel *t,unsigned j)
{
    struct p1_travel_leg *leg=&t->leg[j];
    struct p1_travel_policy *s=&leg->policy;
    struct p1_hall h={0};
    unsigned q=0,span=0,n=0;
    p1_travel_policy_init(s,j!=0,j?t->top_q:0);
    hakios_p1_se4_enter();
    bool open=p1_gates_off() && p1_hall_open(&h);
    bool ready=open && p1_hall_mode(&h,true) &&
        p1_travel_quiet(t,&h,t->resume?3:(j?1:0),j*2,(j && !t->resume)?8:32,&span,&n,&q);
    if (ready && t->preview) p1_travel_policy_init(s,j!=0,q);
    if (!j || t->resume) {t->pre_n=n;t->pre_span=span;}
    if (t->resume) {
        if (j!=1 || t->top || !ready || n!=32) ready=false;
        /* A single DOWN start from the observed interruption. Bound to
         * trial 142's 172.262 ms outbound crossing of this factory band.
         * Terminate at the first verified zero, never repeat a leg. */
        p1_travel_policy_init(s,true,q);
        s->end_us=172000;
    } else if (j && (!t->top || p1_travel_abs((int)q-(int)t->top_q)>128)) ready=false;
    if (ready) (void)p1_travel_drive(t,leg,&h);
    else p1_travel_fail(s,P1_T_SETUP);
    raphael_motor_emergency_stop();
    bool closed=p1_travel_finish_hall(&h,open);
    if (!closed) p1_travel_fail(s,P1_T_RELEASE);
    /* Independent, fresh sensor transaction with both power gates off. */
    if (leg->requested && closed && leg->off && leg->closed && !leaving && !p1_limit_get() && !p1_watch_get()) {
        struct p1_hall post={0};
        bool read=p1_hall_open(&post);
        unsigned after=0;
        bool valid=read && p1_hall_mode(&post,true) &&
            p1_travel_quiet(t,&post,j?2:1,j*2+1,8,&leg->after_span,&leg->after_n,&after);
        leg->after_q=after;
        closed=p1_travel_finish_hall(&post,read);
        leg->endpoint=valid && closed;
        if (!closed) p1_travel_fail(s,P1_T_RELEASE);
        if (!leg->endpoint) p1_travel_fail(s,P1_T_ENDPOINT);
    }
    leg->restored=closed && p1_gates_off();
    hakios_p1_se4_leave();
    if (!j) {t->top=leg->endpoint;t->top_q=leg->after_q;}
    else t->park=leg->endpoint;
    return !s->fault && leg->endpoint && leg->restored;
}
static void
p1_travel_report(struct p1_travel *t,unsigned j)
{
    struct p1_travel_leg *v=&t->leg[j];
    struct p1_travel_policy *s=&v->policy;
    for (unsigned i=0;i<v->saved;i++)
        say("p1travel-private: leg=%u i=%u us=%u xyz=%d,%d,%d q=%u\n",j,i,v->sample[i].us,
            v->sample[i].v[0],v->sample[i].v[1],v->sample[i].v[2],v->sample[i].q);
    say("p1travel: leg=%u command=%u pwm=%u edges=%u power=%u wake=%u phase=%u,%u,%u us=%u cutoff=%u limit=%u off=%u low=%u\n",
        j,v->requested,v->pwm,v->edges,v->power_us,v->wake_us,v->phase_us[0],v->phase_us[1],
        v->phase_us[2],v->ms_us,v->timeout_cut,s->settled_limit,v->off,v->closed);
    say("p1travel: leg=%u samples=%u valid=%u best=%u last=%u after=%u span=%u endpoint=%u post=%u restored=%u fault=%u\n",
        j,v->saved,s->n,s->best,s->prev,v->after_n,v->after_span,v->endpoint,v->after_q,v->restored,s->fault);
}
static bool
p1_oem_roundtrip(void)
{
    struct p1_travel *t=&p1_travel_once;
    uint32_t value=0;
    if (t->tried || !PE_parse_boot_argn("cam_hall",&value,sizeof(value)) || value!=12 ||
        !PE_parse_boot_argn("p1_cycle",&value,sizeof(value)) || value!=1 ||
        !p1_oem_bound() || !raphael_preview_ready || raphael_preview_fault ||
        !ml_get_interrupts_enabled() || leaving) return false;
    t->tried=true;
    lck_mtx_lock(&raphael_preview_lock);
    bool ready=!raphael_session_active && !raphael_session_copying && !front_active && !front_copying &&
        !ios_open && p1_oem_prepare(&t->curve,&t->clock,false);
    bool rose=ready && p1_travel_leg_run(t,0);
    if (rose && t->top && p1_gates_off() && !leaving) {
        /* The OEM leg and Hall transactions have ended. The camera owns
         * its own supplies. A frame failure must not skip retraction. */
        struct raphael_front_shot shot={0};
        t->shot=raphael_camera_front_probe(raphael_front_shot_run,&shot,&shot.retain);
        t->retained=shot.retain;
        if (shot.retain) raphael_preview_fault=true;
    }
    bool returned=t->top && t->leg[0].restored && t->leg[0].closed && !leaving &&
        !p1_limit_get() && !p1_watch_get() && p1_gates_off() && p1_travel_leg_run(t,1);
    bool restored=p1_oem_release();
    t->power_clean=restored;
    bool ok=rose && returned && t->park && restored;
    if (!ok) raphael_motor.fault=true;
    lck_mtx_unlock(&raphael_preview_lock);
    for (unsigned j=0;j<4;j++) for (unsigned i=0;i<t->check_n[j];i++) {
        int16_t *v=t->checks[j][i];
        say("p1travel-private: group=%u i=%u xyz=%d,%d,%d\n",j,i,v[0],v[1],v[2]);
    }
    if (t->pre_n==32) say("p1travel-private: parked=%d,%d,%d\n",t->parked[0],t->parked[1],t->parked[2]);
    for (unsigned i=0;i<2;i++) p1_travel_report(t,i);
    say("p1return: factory-low=1 resume=0\n");
    say("p1travel: ready=%u pre=%u span=%u top=%u shot=%u retain=%u park=%u release=%u ok=%u\n",
        ready,t->pre_n,t->pre_span,t->top,t->shot,t->retained,t->park,restored,ok);
    say("p1hall: stage=12 ready=%u restore=%u motor=%u\n",ok,restored,t->leg[0].requested||t->leg[1].requested);
    return ok;
}

/* Interrupted return, with no sensor capture or UP transition. */
static bool
p1_oem_retract_once(void)
{
    struct p1_travel *t=&p1_travel_once;
    uint32_t arg=0;
    if (t->tried || leaving || !ml_get_interrupts_enabled() ||
        !PE_parse_boot_argn("cam_hall",&arg,sizeof(arg)) || arg!=13 ||
        !PE_parse_boot_argn("p1_retract",&arg,sizeof(arg)) || arg!=143 ||
        PE_parse_boot_argn("p1_cycle",&arg,sizeof(arg)) || !p1_oem_bound() ||
        !raphael_preview_ready || raphael_preview_fault) return false;
    t->tried=t->resume=true;
    lck_mtx_lock(&raphael_preview_lock);
    bool ready=!raphael_session_active && !raphael_session_copying && !front_active && !front_copying &&
        !ios_open && p1_oem_prepare(&t->curve,&t->clock,true);
    memcpy(t->parked,t->curve.row[10],sizeof(t->parked));
    bool down=ready && p1_travel_leg_run(t,1);
    bool released=p1_oem_release();
    bool ok=down && t->park && released;
    if (!ok) raphael_motor.fault=true;
    lck_mtx_unlock(&raphael_preview_lock);
    for (unsigned j=2;j<4;j++) for (unsigned i=0;i<t->check_n[j];i++) {
        int16_t *v=t->checks[j][i];
        say("p1travel-private: group=%u i=%u xyz=%d,%d,%d\n",j,i,v[0],v[1],v[2]);
    }
    p1_travel_report(t,1);
    say("p1return: factory-low=1 resume=1 pre=%u span=%u park=%u release=%u\n",
        t->pre_n,t->pre_span,t->park,released);
    say("p1hall: stage=13 ready=%u restore=%u motor=%u\n",ok,released,t->leg[1].requested);
    return ok;
}

/* Separate from the short interrupted return. No Camera.app, sensor or
 * rise path. Independently confirm a stationary, fully extended module
 * before a normal 825 ms DOWN leg, which itself reopens the Hall sensor. */
static bool
p1_oem_from_top_once(void)
{
    struct p1_travel *t=&p1_travel_once;
    uint32_t a=0;
    if (t->tried || t->resume || leaving || !ml_get_interrupts_enabled() ||
        !PE_parse_boot_argn("cam_hall",&a,sizeof(a)) || a!=14 ||
        !PE_parse_boot_argn("p1_from_top",&a,sizeof(a)) || a!=1 ||
        !PE_parse_boot_argn("adsp",&a,sizeof(a)) || a ||
        PE_parse_boot_argn("p1_cycle",&a,sizeof(a)) ||
        PE_parse_boot_argn("p1_retract",&a,sizeof(a)) ||
        PE_parse_boot_argn("cam_front_probe",&a,sizeof(a)) ||
        PE_parse_boot_argn("cam_front_shot",&a,sizeof(a)) ||
        PE_parse_boot_argn("var_hfs",&a,sizeof(a)) ||
        PE_parse_boot_argn("loader_return_after",&a,sizeof(a)) || !p1_oem_bound() ||
        !raphael_preview_ready || raphael_preview_fault) return false;
    t->tried=t->preview=true;
    lck_mtx_lock(&raphael_preview_lock);
    /* Use the isolated pin/clock preflight without assuming a parked
     * module. Do not set t->resume, which selects the short leg. */
    bool ready=!raphael_session_active && !raphael_session_copying && !front_active && !front_copying &&
        !ios_open && p1_oem_prepare(&t->curve,&t->clock,true);
    if (ready) {
        struct p1_hall h={0};
        hakios_p1_se4_enter();
        bool open=p1_gates_off() && p1_hall_open(&h);
        bool raised=open && p1_hall_mode(&h,true) &&
            p1_travel_quiet(t,&h,1,1,32,&t->pre_span,&t->pre_n,&t->top_q);
        bool clean=p1_travel_finish_hall(&h,open);
        hakios_p1_se4_leave();
        t->top=raised && clean && t->pre_n==32;
    }
    bool down=t->top && !leaving && !p1_limit_get() && !p1_watch_get() &&
        p1_gates_off() && p1_travel_leg_run(t,1);
    bool released=p1_oem_release();
    bool ok=down && t->park && released;
    if (!ok) raphael_motor.fault=true;
    lck_mtx_unlock(&raphael_preview_lock);
    for (unsigned j=1;j<4;j++) for (unsigned i=0;i<t->check_n[j];i++) {
        int16_t *v=t->checks[j][i];
        say("p1travel-private: group=%u i=%u xyz=%d,%d,%d\n",j,i,v[0],v[1],v[2]);
    }
    p1_travel_report(t,1);
    say("p1return: from-top=1 setup=%u pre=%u span=%u top=%u down=%u park=%u release=%u\n",
        ready,t->pre_n,t->pre_span,t->top,down,t->park,released);
    say("p1hall: stage=14 ready=%u restore=%u motor=%u\n",ok,released,t->leg[1].requested);
    return ok;
}
