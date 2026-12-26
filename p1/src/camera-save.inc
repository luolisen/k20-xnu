/* 20F66 temporary camera home. Read mode and recording changes, never inspect
 * frames or Photos contents. Only the opt-in one-shot profile can operate the
 * shutter. A physical touch retires the scheduler for this boot. */
@protocol P1Graph <NSObject>
- (BOOL)isCaptureMirrored;
- (NSInteger)photoEncodingBehavior;
- (NSInteger)videoEncodingBehavior;
@end
@protocol P1Viewfinder <NSObject>
- (id<P1Graph>)_currentGraphConfiguration;
- (NSInteger)currentCaptureDevice;
- (void)changeToMode:(NSInteger)mode device:(NSInteger)device animated:(BOOL)animated;
- (BOOL)startRecording;
- (BOOL)stopRecording;
- (NSInteger)currentCaptureMode;
- (BOOL)isRecording;
- (BOOL)pressShutterButtonWithTouchUpDelay:(double)delay;
- (UIControl *)_imageWell;
@end
static void p1_controller(UIViewController *vc,Class cls,NSMutableArray *seen,unsigned depth) {
    if (!vc || depth>24 || !vc.viewIfLoaded.window || vc.view.hidden) return;
    if ([vc isKindOfClass:cls] && ![seen containsObject:vc]) [seen addObject:vc];
    for (UIViewController *child in vc.childViewControllers) p1_controller(child,cls,seen,depth+1);
    p1_controller(vc.presentedViewController,cls,seen,depth+1);
}
static id<P1Viewfinder> p1_finder(void) {
    Class cls=NSClassFromString(@"CAMViewfinderViewController");
    if (!cls) return nil;
    NSMutableArray *seen=[NSMutableArray array];
    for (UIScene *scene in UIApplication.sharedApplication.connectedScenes) {
        if (scene.activationState!=UISceneActivationStateForegroundActive ||
            ![scene isKindOfClass:UIWindowScene.class]) continue;
        for (UIWindow *win in ((UIWindowScene *)scene).windows)
            if (win.isKeyWindow && !win.hidden) p1_controller(win.rootViewController,cls,seen,0);
    }
    if (seen.count!=1) return nil;
    NSObject *vc=seen.firstObject;
    NSMethodSignature *mode=[vc methodSignatureForSelector:@selector(currentCaptureMode)];
    NSMethodSignature *rec=[vc methodSignatureForSelector:@selector(isRecording)];
    NSMethodSignature *well=[vc methodSignatureForSelector:@selector(_imageWell)];
    if (mode.numberOfArguments!=2 || mode.methodReturnLength!=sizeof(NSInteger) ||
        !strchr("qQ",mode.methodReturnType[0]) || rec.numberOfArguments!=2 ||
        !strchr("Bc",rec.methodReturnType[0]) || well.numberOfArguments!=2 || well.methodReturnType[0]!='@')return nil;
    return (id<P1Viewfinder>)vc;
}
static BOOL p1_well_enabled(UIControl *well) {
    if (![well isKindOfClass:NSClassFromString(@"CAMImageWell")] || ![well isKindOfClass:UIControl.class] ||
        !well.enabled || !well.window.isKeyWindow || !(well.allControlEvents & UIControlEventTouchUpInside))return NO;
    CGPoint pt=CGPointMake(CGRectGetMidX(well.bounds),CGRectGetMidY(well.bounds));
    UIView *target=[well.window hitTest:[well convertPoint:pt toView:well.window] withEvent:nil];
    return target && [target isDescendantOfView:well];
}
#ifdef P1_CAPTURE_RACE
static BOOL p1_untouched(void) {
    int owner=-1;size_t size=sizeof(owner);
    if (p1_taken || sysctlbyname("kern.hakios.p1_ui_taken",&owner,&size,NULL,0) ||
        size!=sizeof(owner) || owner) {p1_taken=YES;return NO;}
    return YES;
}
#endif
static void p1_save_probe(stamp t,struct Status s) {
    static int last=-2;
    id<P1Viewfinder> vc=p1_finder();
    NSInteger mode=vc?[vc currentCaptureMode]:-1;
    BOOL rec=[vc isRecording];
    UIControl *well=[vc _imageWell];
    BOOL ready=p1_well_enabled(well);
    int value=(int)mode*16+rec*8+ready*4+!!s.front*2+!!s.presented;
    if (value!=last || h.probes%25==0) {
        dprintf(out,"P1save: us=%llu mode=%ld recording=%d well=%d front=%u shown=%u\n",
                t,(long)mode,rec,ready,s.front,s.presented);
        last=value;
        if ([vc respondsToSelector:@selector(_currentGraphConfiguration)]) {
            id<P1Graph> graph=[vc _currentGraphConfiguration];
            if ([graph isKindOfClass:NSClassFromString(@"CAMCaptureGraphConfiguration")] &&
                [graph respondsToSelector:@selector(isCaptureMirrored)] &&
                [graph respondsToSelector:@selector(photoEncodingBehavior)] &&
                [graph respondsToSelector:@selector(videoEncodingBehavior)])
                dprintf(out,"P1graph: us=%llu mode=%ld mirror=%d photo=%ld video=%ld front=%u back=%u shown=%u\n",
                    t,(long)mode,[graph isCaptureMirrored],(long)[graph photoEncodingBehavior],
                    (long)[graph videoEncodingBehavior],s.front,s.back,s.presented);
        }
    }
#ifdef P1_CAPTURE_RACE
    static stamp started;
    static BOOL done;
    if (done || serial!=1 || !active || !vc ||
        UIApplication.sharedApplication.applicationState!=UIApplicationStateActive || !p1_untouched())return;
#if P1_CAPTURE_RACE >= 3
    /* Rear capture can also run on a dual camera volume. Only physical
     * input can select the front sensor in that case. */
    if (p1_flips || !h.first || t-h.start<h.first+8000000)return;
    BOOL target=s.back==1 && !s.front && s.presented==1;
#ifdef P1_DUAL_REAR
    if (!started && h.probes%10==0)dprintf(out,"P1race: dual-rear mode=%ld\n",(long)mode);
#else
    if (!started && h.probes%10==0)dprintf(out,"P1race: rear-only mode=%ld\n",(long)mode);
#endif
#else
    if (p1_flips!=1 || t-p1_last_flip<8000000)return;
    BOOL target=s.front==1 && !s.back && s.presented==1;
#endif
#if P1_CAPTURE_RACE == 2 || P1_CAPTURE_RACE == 4
    static stamp requested,recording;
    static BOOL attempted;
    if (!requested) {
        if (mode!=0 || rec || !target)return;
        NSObject *o=(NSObject *)vc;
        NSMethodSignature *dev=[o methodSignatureForSelector:@selector(currentCaptureDevice)];
        NSMethodSignature *change=[o methodSignatureForSelector:@selector(changeToMode:device:animated:)];
        NSMethodSignature *go=[o methodSignatureForSelector:@selector(startRecording)];
        NSMethodSignature *stop=[o methodSignatureForSelector:@selector(stopRecording)];
        if (dev.numberOfArguments!=2 || !strchr("qQ",dev.methodReturnType[0]) ||
            change.numberOfArguments!=5 || change.methodReturnType[0]!='v' ||
            !strchr("qQ",[change getArgumentTypeAtIndex:2][0]) ||
            !strchr("qQ",[change getArgumentTypeAtIndex:3][0]) ||
            !strchr("Bc",[change getArgumentTypeAtIndex:4][0]) ||
            go.numberOfArguments!=2 || !strchr("Bc",go.methodReturnType[0]) ||
            stop.numberOfArguments!=2 || !strchr("Bc",stop.methodReturnType[0])) {
            dprintf(out,"P1race: video refused ABI dev=%s change=%s start=%s stop=%s\n",
                dev.methodReturnType?:"-",change.methodReturnType?:"-",go.methodReturnType?:"-",stop.methodReturnType?:"-");
            done=YES;return;
        }
        NSInteger device=[vc currentCaptureDevice];
        if (!p1_untouched())return;
        requested=now_us();
        dprintf(out,"P1race: mode us=%llu video=1\n",requested);
        [vc changeToMode:1 device:device animated:YES];
        return;
    }
    if (mode!=1)return;
    if (!attempted) {
        if (rec || !target || t-requested<5000000 || !p1_untouched())return;
        attempted=YES;
        stamp go=now_us();
        BOOL sent=[vc startRecording];
        dprintf(out,"P1race: start us=%llu sent=%d\n",go,sent);
        done=!sent;
        return;
    }
    if (!started) {
        if (!rec)return;
        if (!recording)recording=t;
        if (t-recording<5000000 || !p1_untouched())return;
        started=now_us();
        BOOL sent=[vc stopRecording];
        dprintf(out,"P1race: stop us=%llu sent=%d\n",started,sent);
        done=!sent;
        return;
    }
    if (rec)return;
#else
    if (mode!=0 || rec || (!started && !target))return;
    if (!started) {
        NSMethodSignature *sig=[(NSObject *)vc methodSignatureForSelector:@selector(pressShutterButtonWithTouchUpDelay:)];
        done=YES;
        if (sig.numberOfArguments!=3 || !strchr("Bc",sig.methodReturnType[0]) || [sig getArgumentTypeAtIndex:2][0]!='d') {
            dprintf(out,"P1race: refused ABI\n");return;
        }
        if (!p1_untouched())return;
        started=now_us();
        BOOL sent=[vc pressShutterButtonWithTouchUpDelay:0.055];
        dprintf(out,"P1race: shutter us=%llu sent=%d\n",started,sent);
        done=!sent;
        return;
    }
#endif
#ifdef P1_CAMERA_KEEP_FINDER
    done=YES;
    dprintf(out,"P1race: keep finder us=%llu\n",t);
#else
    if (t-started>=5000000) {
        done=YES;
        dprintf(out,"P1race: unavailable us=%llu\n",t);
    } else if (ready && t-started>=200000 && p1_untouched()) {
        done=YES;
        stamp tap=now_us();
        dprintf(out,"P1race: well us=%llu delay=%llu\n",tap,tap-started);
        [well sendActionsForControlEvents:UIControlEventTouchUpInside];
    }
#endif
#endif
}
