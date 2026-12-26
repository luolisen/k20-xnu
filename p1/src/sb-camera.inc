
/* RAM gesture diagnostic only. Return one bit, never an application list.
 * Ask SpringBoard on its main queue, just before each simulated gesture. */
__attribute__((constructor)) static void p1_sb_camera_gate(void) {
    if (!getprogname() || strcmp(getprogname(),"SpringBoard"))return;
    static int ask;
    uint32_t code=notify_register_dispatch("kg.edu.alan.k20.camera.query",&ask,dispatch_get_main_queue(),^(int t){
        (void)t;
        id spring=p1_obj((id)objc_getClass("UIApplication"),"sharedApplication");
        id app=p1_obj(spring,"_accessibilityFrontMostApplication");
        id name=p1_obj(app,"bundleIdentifier");
        int ok=name && p1_has(name,"isEqualToString:") &&
               SEND1(BOOL,name,"isEqualToString:",id,(id)CFSTR("com.apple.camera"));
        say("P1 camera foreground: spring=%d ready=%d bundle=%d camera=%d\n",
            !!spring,!!app,!!name,ok);
        if (ok)(void)notify_post("kg.edu.alan.k20.camera.confirmed");
    });
    say("P1 camera foreground gate: registration=%u\n",code);
}
