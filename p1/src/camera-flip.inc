/* RAM diagnostic only. Use the Camera app's actual flip UIControl once
 * per direction. The user owns the UI after the first physical input. */
static NSString *const P1MirrorKey=@"CAMUserPreferenceMirrorFrontCameraCaptures";
static unsigned p1_flips;
static BOOL p1_taken;
#if P1_CAPTURE_RACE < 3
static stamp p1_last_flip;
static void
p1_find_flip(UIView *node,Class target,NSMutableArray<UIControl *> *found,unsigned depth)
{
    if (!node || depth>50 || node.hidden || node.alpha<=0.01 || !node.userInteractionEnabled) return;
    if ([node isKindOfClass:target] && [node isKindOfClass:UIControl.class]) {
        UIControl *c=(UIControl *)node;
        if (c.enabled && c.window && !CGRectIsEmpty(c.bounds) &&
            CGRectIntersectsRect(c.window.bounds,[c convertRect:c.bounds toView:c.window])) [found addObject:c];
    }
    for (UIView *child in node.subviews) p1_find_flip(child,target,found,depth+1);
}
static void
p1_test_switch(stamp t,unsigned presented,unsigned front,unsigned back)
{
    if (serial!=1 || p1_taken || p1_flips>=2 || !presented || !active ||
        UIApplication.sharedApplication.applicationState!=UIApplicationStateActive ||
        t-h.start<5000000 || (p1_flips && t-p1_last_flip<60000000)) return;
    int taken=-1;
    size_t n=sizeof(taken);
    if (sysctlbyname("kern.hakios.p1_ui_taken",&taken,&n,NULL,0) || n!=sizeof(taken) || taken) {
        p1_taken=YES;
        dprintf(out,"p1flip: skipped owner=%d\n",taken);
        return;
    }
    Class target=NSClassFromString(@"CAMFlipButton");
    NSMutableArray<UIControl *> *buttons=[NSMutableArray array];
    if (target) for (UIScene *scene in UIApplication.sharedApplication.connectedScenes) {
        if (scene.activationState!=UISceneActivationStateForegroundActive ||
            ![scene isKindOfClass:UIWindowScene.class]) continue;
        for (UIWindow *w in ((UIWindowScene *)scene).windows)
            if (w.isKeyWindow) p1_find_flip(w,target,buttons,0);
    }
    UIControl *button=buttons.count==1?buttons.firstObject:nil;
    UIControlEvents events=button.allControlEvents;
    BOOL valid=!!(events & UIControlEventTouchUpInside) &&
        (p1_flips ? front==1 && !back : back==1 && !front);
    if (!valid) {
        if (!(h.probes%10)) dprintf(out,"p1flip: waiting count=%tu mask=%lu front=%u back=%u\n",
            (ptrdiff_t)buttons.count,(unsigned long)events,front,back);
        return;
    }
    ++p1_flips;
    p1_last_flip=t;
    dprintf(out,"p1flip: send=%u us=%llu front=%u back=%u\n",p1_flips,t,front,back);
    [button sendActionsForControlEvents:UIControlEventTouchUpInside];
}
#endif
