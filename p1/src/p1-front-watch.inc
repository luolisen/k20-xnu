/* Passive observer for the first on-device press tests. Sole owner is the
 * front capture worker, from a fully raised, powered-off leg until before
 * front_active is released. The separate SE4 mutex covers bus transactions
 * only. No waits for DRDY on the frame path. No motor commands here. */
#include "p1-front-press.h"
static struct {
    struct p1_hall hall;
    struct p1_press_cal cal;
    uint64_t last,begin,peak_gap,samples,top,hits,other;
    unsigned cycle,high,low,reason;
    bool owned,open,active,edge,armed,failed,restored;
} p1_front_watch;

static void
p1_front_watch_end(void)
{
    if (!p1_front_watch.owned) return;
    p1_front_watch.active=p1_front_watch.armed=false;
    hakios_p1_se4_enter();
    bool mode=!p1_front_watch.open || p1_hall_mode(&p1_front_watch.hall,false);
    bool closed=p1_hall_close(&p1_front_watch.hall);
    hakios_p1_se4_leave();
    p1_front_watch.owned=false;
    say("P1press: edges cycle=%u high=%u low=%u reason=%u\n",
        p1_front_watch.cycle,p1_front_watch.high,p1_front_watch.low,p1_front_watch.reason);
    p1_front_watch.restored=mode && closed;
    say("P1press: cycle=%u samples=%llu top=%llu hits=%llu other=%llu gap_ms=%llu elapsed_ms=%llu failed=%u restored=%u\n",
        p1_front_watch.cycle,p1_front_watch.samples,p1_front_watch.top,p1_front_watch.hits,
        p1_front_watch.other,p1_front_watch.peak_gap,ios_ms()-p1_front_watch.begin,
        p1_front_watch.failed,p1_front_watch.restored);
}
static bool
p1_front_watch_idle(void)
{
    if (leaving || !ml_get_interrupts_enabled() || !raphael_motor.ready || !raphael_motor.up ||
        raphael_motor.fault || raphael_motor.dirty || p1_limit_get() || p1_watch_get() ||
        p1_camera_cycle!=p1_front_watch.cycle) return false;
    for (unsigned i=2;i<=4;i+=2) {
        const struct raphael_probe_pin *p=&raphael_motor.gpio[i];
        if (!p->base || rd(p->base)!=p->cfg || (rd(p->base+4)&2u)) return false;
    }
    return true;
}
static void
p1_front_watch_begin(void)
{
    uint32_t diag=0;
    if (!PE_parse_boot_argn("p1_camdiag",&diag,sizeof(diag)) || diag!=1 || !p1_front_profile())return;
    uint64_t n=0;
    const uint8_t *raw=hakios_wifi_file("raphael-press.bin",&n);
    if (!raw || p1_front_watch.owned)return;
    bzero(&p1_front_watch,sizeof(p1_front_watch));
    struct p1_travel *t=&p1_camera_travel;
    p1_front_watch.cycle=p1_camera_cycle;
    if (!t->preview || !t->top || !t->leg[0].endpoint || !t->leg[0].restored ||
        !t->leg[0].off || t->leg[1].requested || !p1_front_watch_idle() ||
        !p1_lift_electrical_idle() || !p1_press_read(&p1_front_watch.cal,&t->curve,raw,n)) {
        say("P1press: refused profile cycle=%u\n",p1_camera_cycle);return;
    }
    p1_front_watch.begin=ios_ms();
    p1_front_watch.owned=true;
    hakios_p1_se4_enter();
    p1_front_watch.open=p1_hall_open(&p1_front_watch.hall);
    p1_front_watch.active=p1_front_watch.open && p1_hall_mode(&p1_front_watch.hall,true);
    /* DRDY stays low until read. Capture its high level here, before a
     * frame worker sleep or the first CCI transaction can hide that edge. */
    if (p1_front_watch.active) {
        p1_front_watch.edge=(rd(p1_front_watch.hall.pin[1].base+4)&1u)!=0;
        p1_front_watch.high=p1_front_watch.edge;
    }
    hakios_p1_se4_leave();
    p1_front_watch.last=ios_ms();
    if (!p1_front_watch.active) {
        p1_front_watch.reason=1;
        p1_front_watch.failed=true;
        p1_front_watch_end();
        return;
    }
    say("P1press: observing cycle=%u motor=0\n",p1_camera_cycle);
}
static void
p1_front_watch_poll(void)
{
    if (!p1_front_watch.active) return;
    uint64_t now=ios_ms();
    if (!p1_front_watch_idle()) {p1_front_watch.reason=2;goto fail;}
    if (now<p1_front_watch.last || now-p1_front_watch.last>=100) {p1_front_watch.reason=3;goto fail;}
    struct p1_hall *h=&p1_front_watch.hall;
    if (rd(h->pin[1].base+4)&1u) {p1_front_watch.high++;p1_front_watch.edge=true;return;}
    p1_front_watch.low++;
    if (!p1_front_watch.edge) return;
    p1_front_watch.edge=false;
    int16_t v[3]={0};
    hakios_p1_se4_enter();
    bool ok=p1_hall_convert(h,v);
    hakios_p1_se4_leave();
    if (!ok) {p1_front_watch.reason=4;goto fail;}
    if (rd(h->pin[1].base+4)&1u) {p1_front_watch.edge=true;p1_front_watch.high++;}
    uint64_t gap=now-p1_front_watch.last;
    if (gap>p1_front_watch.peak_gap)p1_front_watch.peak_gap=gap;
    p1_front_watch.last=now;
    p1_front_watch.samples++;
    struct p1_travel_position pos={0};
    bool raised=p1_front_position(&p1_camera_travel.curve,false,v,&pos) && pos.top;
    bool hit=p1_press_match(&p1_front_watch.cal,v,p1_front_watch.armed);
    if (hit) {
        if (!p1_front_watch.hits)say("P1press: trigger cycle=%u sample=%llu motor=0\n",
            p1_camera_cycle,p1_front_watch.samples);
        p1_front_watch.hits++;
    }
    if (raised) {
        p1_front_watch.top++;
        if (!p1_front_watch.armed && !p1_front_watch.other && p1_front_watch.top==8) {
            p1_front_watch.armed=true;
            say("P1press: armed cycle=%u top=8 motor=0\n",p1_camera_cycle);
        }
    } else p1_front_watch.other++;
    return;
fail:
    p1_front_watch.failed=true;
    p1_front_watch_end();
}
