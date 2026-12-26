
/* iOS 16.5 on Raphael. Prepare the existing off-screen App Library view on
 * SpringBoard's main queue. Never present a controller or drive an animation.
 * The optional timing probes are compiled only into the perf image. */
static unsigned long long p1_ui_us(void) {
    static mach_timebase_info_data_t tb;
    if (!tb.denom) mach_timebase_info(&tb);
    uint64_t ticks=mach_absolute_time();
    return (unsigned long long)(((__uint128_t)ticks*tb.numer)/tb.denom/1000);
}
static int p1_has(id obj,const char *name) {
    return obj && class_respondsToSelector(object_getClass(obj),sel_registerName(name));
}
static id p1_obj(id obj,const char *name) {
    if (!p1_has(obj,name))return NULL;
    Method m=class_getInstanceMethod(object_getClass(obj),sel_registerName(name));
    if(!m || method_getNumberOfArguments(m)!=2 || method_getTypeEncoding(m)[0]!='@')return NULL;
    return SEND(id,obj,name);
}
static void p1_warm_library(void) {
    unsigned long long t=p1_ui_us();
    id icons=p1_obj((id)objc_getClass("SBIconController"),"sharedInstanceIfExists");
    id all=p1_obj(icons,"_libraryViewControllers");
    id it=p1_obj(all,"objectEnumerator");
    id vc=p1_obj(it,"nextObject");
    Class library=objc_getClass("SBHLibraryViewController");
    if(!vc)vc=p1_obj(icons,"overlayLibraryViewController");
    if(!library || !p1_has(vc,"isKindOfClass:") || !SEND1(BOOL,vc,"isKindOfClass:",Class,library) ||
       !p1_has(vc,"isViewLoaded") || !p1_has(vc,"loadViewIfNeeded") ||
       !p1_has(icons,"isMainDisplayLibraryViewVisible") || SEND(BOOL,icons,"isMainDisplayLibraryViewVisible")) {
        say("p1warm: skipped icons=%s collection=%s item=%s\n",icons?object_getClassName(icons):"-",
            all?object_getClassName(all):"-",vc?object_getClassName(vc):"-");return;
    }
    int before=SEND(BOOL,vc,"isViewLoaded");
    id view=p1_obj(vc,"viewIfLoaded");
    if (view && p1_obj(view,"window")) {say("p1warm: already attached\n");return;}
    unsigned long long t1=p1_ui_us();
    SEND(void,vc,"loadViewIfNeeded");
    unsigned long long t2=p1_ui_us();
    view=p1_obj(vc,"viewIfLoaded");
    if(view && !p1_obj(view,"window") && p1_has(view,"layoutIfNeeded"))SEND(void,view,"layoutIfNeeded");
    say("p1warm: before=%d after=%d lookup=%llu load=%llu layout=%llu us\n",
        before,(int)SEND(BOOL,vc,"isViewLoaded"),t1-t,t2-t1,p1_ui_us()-t2);
}
__attribute__((constructor)) static void p1_sb_warm_init(void) {
    const char *p=getprogname();
    if(!p || strcmp(p,"SpringBoard"))return;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,20*NSEC_PER_SEC),dispatch_get_main_queue(),^{
        p1_warm_library();
    });
}
