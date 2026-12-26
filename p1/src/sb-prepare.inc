/* 20F66. The first drag selects the trailing library child of the overlay.
 * Materialize that child while the parent is still hidden. Never create an
 * overlay, change progress/visibility or replace an existing sidebar. */
static int p1_prep_type(id obj,const char *name,const char *types) {
    if(!p1_has(obj,name))return 0;
    Method m=class_getInstanceMethod(object_getClass(obj),sel_registerName(name));
    if(!m || method_getNumberOfArguments(m)+1!=strlen(types))return 0;
    char buf[64]={0};
    method_getReturnType(m,buf,sizeof(buf));
    if(buf[0]!=types[0] || buf[1])return 0;
    for(unsigned i=0;i<method_getNumberOfArguments(m);i++) {
        method_getArgumentType(m,i,buf,sizeof(buf));
        if(buf[0]!=types[1+i] || buf[1])return 0;
    }
    return 1;
}
static int p1_prep_bool(id obj,const char *name) {
    return p1_prep_type(obj,name,"B@:")?!!SEND(BOOL,obj,name):-1;
}
/* Preparing an off-screen child can occupy the main queue for over 100 ms.
 * Give an app launch, a locked screen or a moving home page priority. Use
 * the same 20F66 accessors as the RAM home and Camera foreground checks. */
static int p1_prep_home(void) {
    id icons=p1_obj((id)objc_getClass("SBIconController"),"sharedInstanceIfExists");
    id manager=p1_obj(icons,"iconManager"),root=p1_obj(manager,"rootFolderController");
    id lock=p1_obj((id)objc_getClass("SBLockScreenManager"),"sharedInstanceIfExists");
    id spring=p1_obj((id)objc_getClass("UIApplication"),"sharedApplication");
    if(p1_prep_bool(lock,"isUILocked")!=0 || p1_prep_bool(icons,"areHomeScreenIconsOccluded")!=0 ||
       p1_prep_bool(icons,"isMainDisplayLibraryViewVisible")!=0 || p1_prep_bool(root,"isScrolling")!=0 ||
       p1_prep_bool(manager,"isEditing")!=0 || !p1_prep_type(spring,"_accessibilityFrontMostApplication","@@:"))
        return 0;
    id front=p1_obj(spring,"_accessibilityFrontMostApplication");
    if(!front)return 1;
    id name=p1_obj(front,"bundleIdentifier");
    return name && p1_has(name,"isEqualToString:") &&
        SEND1(BOOL,name,"isEqualToString:",id,(id)CFSTR("com.apple.springboard"));
}
static int p1_prep_still(id icons,id overlay,id vc,id shield) {
    id manager=p1_obj(icons,"iconManager");
    return p1_prep_bool(icons,"isMainDisplayLibraryViewVisible")==0 &&
        p1_prep_bool(manager,"isScrolling")==0 && p1_prep_bool(manager,"isEditing")==0 &&
        p1_prep_bool(overlay,"isDismissing")==0 && p1_prep_bool(overlay,"isOverlayAppearing")==0 &&
        p1_prep_bool(overlay,"isAnimatingPresentationProgress")==0 &&
        p1_prep_bool(vc,"isTransitioningPresentationProgress")==0 &&
        p1_prep_type(vc,"presentationProgress","d@:") && SEND(double,vc,"presentationProgress")==0.0 &&
        p1_prep_bool(shield,"isHidden")==1;
}
static void p1_prepare_sidebar(void) {
    id icons=p1_obj((id)objc_getClass("SBIconController"),"sharedInstanceIfExists");
    id overlay=p1_obj(icons,"homeScreenOverlayController"),vc=p1_obj(overlay,"overlayViewController");
    id view=p1_obj(vc,"viewIfLoaded"),shield=p1_obj(overlay,"window");
    if(!shield)shield=view;
    id trailing=p1_obj(vc,"trailingSidebarViewController"),container=p1_obj(vc,"contentViewController");
    id attached=p1_obj(container,"avocadoViewController");
    Class library=objc_getClass("SBHLibraryViewController");
    int kind=trailing && library && p1_has(trailing,"isKindOfClass:") &&
             SEND1(BOOL,trailing,"isKindOfClass:",Class,library);
    int directed=p1_prep_bool(vc,"isFromLeading");
    int still=p1_prep_still(icons,overlay,vc,shield);
    if(!view || !still || !kind || attached || directed<0 ||
       !p1_prep_type(container,"avocadoViewController","@@:") ||
       !p1_prep_type(vc,"setFromLeading:","v@:B") ||
       p1_obj(icons,"overlayLibraryViewController")!=trailing) {
        say("p1prepare: skipped overlay=%d loaded=%d container=%d trailing=%d existing=%d leading=%d hidden=%d still=%d\n",
            !!overlay,!!view,!!container,kind,!!attached,directed,p1_prep_bool(shield,"isHidden"),still);
        return;
    }
    unsigned long long start=p1_ui_us();
    /* A fresh hidden container defaults to leading with no child (run 87).
     * Select the existing trailing child through the system setter. The
     * leading gesture can select its own child through the same method. */
    SEND1(void,vc,"setFromLeading:",BOOL,NO);
    unsigned long long elapsed=p1_ui_us()-start;
    int linked=p1_obj(container,"avocadoViewController")==trailing;
    say("p1prepare: linked=%d still=%d us=%llu elapsed=%llu from=%d to=%d\n",
        linked,p1_prep_still(icons,overlay,vc,shield),start,elapsed,directed,p1_prep_bool(vc,"isFromLeading"));
}
__attribute__((constructor)) static void p1_prep_init(void) {
    if(!getprogname() || strcmp(getprogname(),"SpringBoard"))return;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,20*NSEC_PER_SEC),dispatch_get_main_queue(),^{
        /* Avoid joining startup work that kept the main queue blocked. */
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,2*NSEC_PER_SEC),dispatch_get_main_queue(),^{
            if(!p1_prep_home()){say("p1prepare: home=0 recheck=-1\n");return;}
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW,350*NSEC_PER_MSEC),dispatch_get_main_queue(),^{
                int ready=p1_prep_home();
                say("p1prepare: home=1 recheck=%d\n",ready);
                if(ready)p1_prepare_sidebar();
            });
        });
    });
}
