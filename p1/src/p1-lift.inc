/* Read the complete position chain with both motor gates left untouched. */
#include "p1-position.h"
static bool
p1_lift_calibration(struct p1_curve *c)
{
    uint64_t n=0;
    const uint8_t *raw=hakios_wifi_file("raphael-hall.bin",&n);
    return p1_curve_read(c,raw,n);
}
static bool
p1_lift_electrical_idle(void)
{
    if (!raphael_motor.ready || raphael_motor.dirty || raphael_motor.fault)
        return false;
    uint8_t value=0;
    for (unsigned i=0;i<7;i++)
        if (!raphael_motor_read(&raphael_motor.pwm,raphael_motor_pwm_regs[i],&value) ||
            value!=raphael_motor.pwm_saved[i]) return false;
    for (unsigned i=0;i<6;i++)
        if (!raphael_motor_read(&raphael_motor.pin,raphael_motor_pin_regs[i],&value) ||
            value!=raphael_motor.pin_saved[i]) return false;
    for (unsigned i=0;i<5;i++) {
        const struct raphael_probe_pin *p=&raphael_motor.gpio[i];
        if (rd(p->base)!=p->cfg || ((rd(p->base+4)^p->io)&2)) return false;
    }
    return !(raphael_motor.pwm_saved[6]&0x82u) && !(raphael_motor.gpio[2].io&2u);
}
static bool
p1_lift_idle(void)
{
    return !raphael_motor.up && p1_lift_electrical_idle();
}
static bool
p1_lift_observe(void)
{
    struct p1_curve c={0};
    struct p1_hall h={0};
    bool profile=p1_lift_calibration(&c);
    bool idle=profile && raphael_motor_init() && p1_lift_idle();
    if (!idle) {say("p1lift: calibration=%u idle=0 motor=0\n",profile);return false;}
    hakios_p1_se4_enter();
    bool open=p1_hall_open(&h);
    bool ok=open && p1_hall_mode(&h,true);
    uint64_t first=ios_ms(),last=first;
    unsigned count=0,home=0,changed=0,low=~0u,high=0;
    int16_t previous[3]={0};
    for (unsigned i=0;ok && i<32;i++) {
        int16_t v[3]={0};
        struct p1_location p={0};
        ok=p1_hall_sample(&h,v) && p1_locate(&c,v,&p);
        uint64_t now=ios_ms();
        if (!ok || (i && (now<=last || now-last>30))) {ok=false;break;}
        if (p.home && !p.top) home++;
        if (i && p1_distance2(v,previous)) changed++;
        if (p.q10<low) low=p.q10;
        if (p.q10>high) high=p.q10;
        memcpy(previous,v,sizeof(previous));last=now;count++;
    }
    bool down=open && p1_hall_mode(&h,false);
    bool closed=p1_hall_close(&h);
    hakios_p1_se4_leave();
    bool idle_after=p1_lift_idle();
    ok=ok && count==32 && home==count && changed && high-low<128 && down && closed && idle_after;
    say("p1lift: calibration=%u idle=%u samples=%u home=%u changes=%u span=%u ms=%llu down=%u restored=%u idle_after=%u motor=0\n",
        profile,idle,count,home,changed,count?high-low:0,last-first,down,closed,idle_after);
    say("p1hall: stage=4 ready=%u restore=%u motor=0\n",ok,closed && down && idle_after);
    return ok;
}
