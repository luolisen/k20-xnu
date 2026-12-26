/* Sample off-state Hall field drift without configuring any motor pin or
 * writing to its PWM. Raw axes only appear in the restricted run logs. */
static bool
p1_field_track(void)
{
    struct p1_hall h={0};
    struct p1_curve c={0};
    bool idle=p1_lift_calibration(&c) && raphael_motor_init() && p1_lift_idle();
    if (!idle) return false;
    hakios_p1_se4_enter();
    bool opened=p1_hall_open(&h);
    bool ok=opened && p1_hall_mode(&h,true);
    uint64_t start=ios_ms(),last=start;
    unsigned sampled=0,valid=0,home=0,low=~0u,high=0;
    for (unsigned i=0;ok && i<128;i++) {
        int16_t v[3]={0};
        struct p1_location p={0};
        if (leaving || !p1_hall_sample(&h,v)) {ok=false;break;}
        uint64_t now=ios_ms();
        if (i && (now<=last || now-last>30)) {ok=false;break;}
        sampled++;last=now;
        bool located=p1_locate(&c,v,&p);
        if (located) {
            valid++;home+=p.home;
            if (p.q10<low) low=p.q10;
            if (p.q10>high) high=p.q10;
        }
        say("p1field-private: i=%u ms=%llu xyz=%d,%d,%d q=%u valid=%u home=%u\n",
            i,now-start,v[0],v[1],v[2],p.q10,located,p.home);
    }
    bool down=opened && p1_hall_mode(&h,false);
    bool restored=p1_hall_close(&h);
    hakios_p1_se4_leave();
    bool after=p1_lift_idle();
    bool pass=ok && sampled==128 && down && restored && after;
    say("p1field: samples=%u valid=%u home=%u span=%u elapsed=%llu down=%u restored=%u idle=%u motor=0\n",
        sampled,valid,home,valid?high-low:0,last-start,down,restored,after);
    say("p1hall: stage=8 ready=%u restore=%u motor=0\n",pass,down && restored && after);
    return pass;
}
