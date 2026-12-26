/* Electrical-only PMIC pad test, independent of absolute lift position.
 * Both TLMM gates are clamped to ground for the entire experiment. Never
 * assert a gate or request a step. The position interlock for motion is
 * unchanged. Check all three axes for stability with the motor isolated. */
static bool
p1_loopback_stable(struct p1_hall *h,const struct p1_curve *c,int16_t reference[3],bool after)
{
    unsigned changed=0;
    uint64_t last=0;
    for (unsigned i=0;i<32;i++) {
        int16_t v[3]={0};
        struct p1_location p={0};
        if (leaving || !p1_gates_off() || !p1_hall_sample(h,v) || !p1_locate(c,v,&p) ||
            p.top || p.nearest!=0 || v[2]>=0 || p.q10>=512) return false;
        uint64_t now=ios_ms();
        if (last && (now<=last || now-last>18)) return false;
        if (!i && !after) memcpy(reference,v,sizeof(v));
        uint64_t distance=p1_distance2(reference,v);
        if (distance*256>=c->gap2) return false;
        if (distance) changed++;
        last=now;
    }
    return changed>0;
}
static bool
p1_loopback_group(const struct p1_curve *c,int16_t reference[3],bool after)
{
    struct p1_hall h={0};
    hakios_p1_se4_enter();
    bool open=p1_hall_open(&h);
    bool stable=open && p1_hall_mode(&h,true) && p1_loopback_stable(&h,c,reference,after);
    bool down=open && p1_hall_mode(&h,false);
    bool clean=p1_hall_close(&h);
    hakios_p1_se4_leave();
    say("p1wire: after=%u stable=%u down=%u clean=%u gates=%u motor=0\n",after,stable,down,clean,p1_gates_off());
    return stable && down && clean && p1_gates_off();
}
static bool
p1_loopback(void)
{
    struct p1_curve c={0};
    int16_t reference[3]={0};
    if (!p1_lift_calibration(&c) || !raphael_motor_init() || !p1_motor_parked() ||
        p1_limit_get() || p1_watch_get() || raphael_motor.fault) return false;
    raphael_motor.dirty=true;
    uint8_t input=255;
    bool isolated=raphael_probe_gpio(&raphael_motor.gpio[2],false) &&
        raphael_probe_gpio(&raphael_motor.gpio[4],false) && p1_gates_off();
    bool before=isolated && p1_loopback_group(&c,reference,false);
    bool ready=before && p1_gates_off() &&
        raphael_motor_read(&raphael_motor.pin,0x43,&input) && !input &&
        p1_route_pwm() && p1_gates_off() && raphael_motor_write(&raphael_motor.pin,0x40,2) && p1_gates_off();
    bool slow=ready && p1_measure_pwm(625000,640000);
    bool fast=slow && p1_measure_pwm(52083,53333);
    raphael_motor_emergency_stop();
    bool off=p1_gates_off();
    bool disabled=off && raphael_motor_write(&raphael_motor.pwm,0x46,raphael_motor.pwm_saved[6]);
    bool after=before && disabled && p1_loopback_group(&c,reference,true);
    bool restored=off && p1_gates_off() && raphael_motor_restore() && p1_lift_idle();
    bool pass=isolated && before && ready && slow && fast && disabled && after && restored;
    say("p1wire: isolated=%u before=%u disabled=%u after=%u motor=0\n",isolated,before,disabled,after);
    say("p1wave: ready=%u input=%u slow=%u fast=%u off=%u restored=%u stationary=%u motor=0\n",
        ready,input,slow,fast,off,restored,after);
    say("p1hall: stage=9 ready=%u restore=%u motor=0\n",pass,restored);
    return pass;
}
