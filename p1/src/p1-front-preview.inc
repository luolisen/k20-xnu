/* Called under raphael_preview_lock, only for a real stream transition.
 * No Hall lease, PWM ownership or motor power is held while imaging. */
static struct p1_travel p1_camera_travel;
static unsigned p1_camera_cycle;
static bool
p1_front_profile(void)
{
    uint32_t a=0;
    return PE_parse_boot_argn("cam_front_session",&a,sizeof(a)) && a==1 &&
        !PE_parse_boot_argn("cam_hall",&a,sizeof(a)) &&
        !PE_parse_boot_argn("p1_cycle",&a,sizeof(a)) &&
        !PE_parse_boot_argn("p1_retract",&a,sizeof(a)) &&
        !PE_parse_boot_argn("p1_from_top",&a,sizeof(a)) &&
        !PE_parse_boot_argn("cam_front_probe",&a,sizeof(a)) &&
        !PE_parse_boot_argn("cam_front_shot",&a,sizeof(a)) && p1_oem_profile();
}

static bool
p1_preview_drive_setup(struct p1_oem_clock *clk)
{
    if (leaving || !ml_get_interrupts_enabled() || p1_watch_get() || p1_limit_get() ||
        !p1_lift_electrical_idle() || raphael_motor.subtype!=0x0b) return false;
    /* These pins are released between open and close. Verify ownership
     * again before changing them, regardless of mechanical position. */
    for (unsigned i=0;i<5;i++) {
        struct raphael_probe_pin *p=&raphael_motor.gpio[i];
        if ((p->cfg&0x23cu) || (p->io&2u) || ((rd(p->base+4)^p->io)&3u)) return false;
    }
    if (!p1_limit_ready) {
        timer_call_setup(&p1_limit_timer,p1_limit_cut,NULL);
        p1_limit_ready=true;
    }
    raphael_motor.dirty=true;
    return raphael_probe_gpio(&raphael_motor.gpio[2],false) &&
        raphael_probe_gpio(&raphael_motor.gpio[4],false) && p1_gates_off() &&
        raphael_probe_gpio(&raphael_motor.gpio[0],false) &&
        raphael_probe_gpio(&raphael_motor.gpio[1],true) && p1_pin_level(0,false) &&
        p1_pin_level(1,true) && p1_route_pwm() &&
        raphael_motor_write(&raphael_motor.pin,0x40,2) &&
        p1_oem_get_rate(&clk->rate[0],0) && p1_oem_get_rate(&clk->rate[1],1) &&
        p1_oem_disable() && p1_gates_off();
}
static bool
raphael_motor_move(bool up)
{
    struct p1_travel *t=&p1_camera_travel;
    unsigned leg=up?0:1;
    if (!raphael_motor.ready || raphael_motor.fault || leaving ||
        !raphael_preview_ready || !front_enabled || !p1_front_profile()) return false;
    if (up==raphael_motor.up) return true;
    if (up) {
        if (raphael_preview_fault || !ios_open || front_active || front_copying ||
            raphael_session_active || raphael_session_copying || raphael_session_exit) return false;
        bzero(t,sizeof(*t));
        t->preview=true;
        if (!p1_lift_calibration(&t->curve)) return false;
        p1_camera_cycle++;
    } else if (!t->preview || !t->top || t->leg[1].requested) return false;
    bool setup=p1_preview_drive_setup(&t->clock);
    bool moved=setup && p1_travel_leg_run(t,leg);
    raphael_motor_emergency_stop();
    bool released=!p1_watch_get() && !p1_limit_get() &&
        (!raphael_motor.dirty || (p1_gates_off() && raphael_motor_restore())) &&
        p1_lift_electrical_idle();
    bool ok=moved && released;
    if (ok) {raphael_motor.up=up;raphael_motor.uncertain=false;}
    else if (t->leg[leg].requested || !released || !up) {
        raphael_motor.fault=true;
        if (t->leg[leg].requested) raphael_motor.uncertain=true;
    }
    if (raphael_motor.uncertain)
        say("p1front: unverified position cycle=%u leg=%u command=%u pwm=%u off=%u\n",
            p1_camera_cycle,leg,t->leg[leg].requested,t->leg[leg].pwm,t->leg[leg].off);
    /* Retain the raw trace in the private console only, after cutoff. */
    say("p1front: cycle=%u leg=%u setup=%u moved=%u release=%u up=%u fault=%u\n",
        p1_camera_cycle,leg,setup,moved,released,raphael_motor.up,raphael_motor.fault);
    for (unsigned j=2*leg;j<=2*leg+1;j++) {
        for (unsigned i=0;i<t->check_n[j];i++) {
            int16_t *v=t->checks[j][i];
            say("p1travel-private: group=%u i=%u xyz=%d,%d,%d\n",j,i,v[0],v[1],v[2]);
        }
    }
    p1_travel_report(t,leg);
    return ok;
}
