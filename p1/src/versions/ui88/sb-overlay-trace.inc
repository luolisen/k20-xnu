/* Only loaded in a trace-marked perf RAM volume. These selectors belong to
 * the last-page overlay path of 20F66, not the floating-dock library.
 * Verify the concrete method, return and every argument before wrapping. */
#include <pthread.h>
static IMP p1_overlay_method(const char *owner,const char *name,const char *types,IMP replacement) {
    Class cls=objc_getClass(owner);
    if(!cls)return NULL;
    unsigned n=0;Method *list=class_copyMethodList(cls,&n);
    IMP old=NULL;
    for(unsigned i=0;i<n;i++) {
        Method m=list[i];
        if(strcmp(sel_getName(method_getName(m)),name))continue;
        unsigned count=method_getNumberOfArguments(m);
        char buf[64]={0};
        method_getReturnType(m,buf,sizeof(buf));
        int match=count+1==strlen(types) && buf[0]==types[0] && !buf[1];
        for(unsigned j=0;match && j<count;j++) {
            method_getArgumentType(m,j,buf,sizeof(buf));
            char type=types[j+1];
            if(type=='?')match=!strcmp(buf,"@?");
            else match=buf[0]==type && !buf[1];
        }
        if(match)old=method_setImplementation(m,replacement);
        else say("p1ui: skipped %s %s abi=%s\n",owner,name,method_getTypeEncoding(m));
        break;
    }
    free(list);return old;
}
/* Measure on the main thread only. No formatting, allocation or console IO
 * in the gesture path. Drain on the next desktop query. */
static struct { const char *name;unsigned long long t,dt; } p1_intervals[768];
static unsigned p1_used,p1_dropped;
static void p1_interval(const char *name,unsigned long long start) {
    unsigned long long end=p1_ui_us();
    if(end<start+400 || !pthread_main_np())return;
    if(p1_used>=sizeof(p1_intervals)/sizeof(*p1_intervals)){p1_dropped++;return;}
    p1_intervals[p1_used++]=(__typeof__(p1_intervals[0])){name,start,end-start};
}
static void p1_drain_trace(void) {
    for(unsigned i=0;i<p1_used;i++)
        say("p1trace: %s start=%llu us=%llu\n",p1_intervals[i].name,p1_intervals[i].t,p1_intervals[i].dt);
    if(p1_dropped)say("p1ui: trace_dropped=%u\n",p1_dropped);
    p1_used=p1_dropped=0;
}
#define P1_WRAP(fn,params,args) static void (*fn##_old) params; \
    static void fn params {unsigned long long t=p1_ui_us();fn##_old args;p1_interval(#fn,t);}
#define P1_BOOL(fn) P1_WRAP(fn,(id obj,SEL s,BOOL b),(obj,s,b))
#define P1_NONE(fn) P1_WRAP(fn,(id obj,SEL s),(obj,s))
P1_WRAP(last_page,(id obj,SEL s,id manager,id root,double amount),(obj,s,manager,root,amount))
P1_WRAP(last_manager,(id obj,SEL s,id root,double amount),(obj,s,root,amount))
P1_WRAP(overlay_progress,(id obj,SEL s,double d,BOOL a,BOOL b,BOOL c,id block),(obj,s,d,a,b,c,block))
P1_WRAP(overlay_prepare,(id obj,SEL s,double d,double last),(obj,s,d,last))
P1_WRAP(view_progress,(id obj,SEL s,double d,BOOL a,BOOL b,id block),(obj,s,d,a,b,block))
P1_WRAP(view_update,(id obj,SEL s,double d,long long mode,id opt,id block),(obj,s,d,mode,opt,block))
P1_WRAP(view_constraints,(id obj,SEL s,double d,BOOL b),(obj,s,d,b))
P1_BOOL(display_active)
P1_BOOL(overlay_hidden)
P1_BOOL(view_leading)
P1_BOOL(view_appear)
P1_BOOL(view_appeared)
P1_NONE(view_will_layout)
P1_NONE(view_background)
P1_NONE(overlay_gesture)
static id (*overlay_lookup_old)(id,SEL);
static id overlay_lookup(id obj,SEL s) {
    unsigned long long t=p1_ui_us();id result=overlay_lookup_old(obj,s);
    p1_interval("overlay_lookup",t);return result;
}
#define P1_METHOD(tag,cls,method,types) do{tag##_old=(__typeof__(tag##_old))p1_overlay_method(cls,method,types,(IMP)tag);ok+=!!tag##_old;all++;}while(0)
__attribute__((constructor)) static void p1_overlay_init(void) {
    if(!getprogname() || strcmp(getprogname(),"SpringBoard"))return;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,16*NSEC_PER_SEC),dispatch_get_main_queue(),^{
        const char *ctr="SBHomeScreenOverlayController",*vc="SBHomeScreenOverlayViewController";
        unsigned ok=0,all=0;
        P1_METHOD(last_manager,"SBHIconManager","rootFolderController:didOverscrollOnLastPageByAmount:","v@:@d");
        P1_METHOD(last_page,"SBIconController","iconManager:rootFolderController:didOverscrollOnLastPageByAmount:","v@:@@d");
        P1_METHOD(overlay_lookup,"SBIconController","_homeScreenOverlayControllerIfNeeded","@@:");
        P1_METHOD(overlay_progress,ctr,"setPresentationProgress:fromLeading:interactive:animated:completionHandler:","v@:dBBB?");
        P1_METHOD(overlay_prepare,ctr,"prepareToSetPresentationProgress:fromPresentationProgress:","v@:dd");
        P1_METHOD(display_active,ctr,"_setDisplayLayoutElementActive:","v@:B");
        P1_METHOD(overlay_hidden,ctr,"_setHidden:","v@:B");
        P1_METHOD(overlay_gesture,ctr,"_addSystemGestureRecognizer","v@:");
        P1_METHOD(view_progress,vc,"setPresentationProgress:interactive:animated:completionHandler:","v@:dBB?");
        P1_METHOD(view_update,vc,"setPresentationProgress:withAnimationUpdateMode:overrideAnimationSettings:completionHandler:","v@:dq@?");
        P1_METHOD(view_constraints,vc,"_updateConstraintsForPresentationProgress:layoutIfNeeded:","v@:dB");
        P1_METHOD(view_leading,vc,"setFromLeading:","v@:B");
        P1_METHOD(view_appear,vc,"viewWillAppear:","v@:B");
        P1_METHOD(view_appeared,vc,"viewDidAppear:","v@:B");
        P1_METHOD(view_will_layout,vc,"viewWillLayoutSubviews","v@:");
        P1_METHOD(view_background,vc,"_updateBackgroundView","v@:");
        say("p1ui: installed=%u requested=%u\n",ok,all);
    });
}
#define P1_DRAIN_TRACE() p1_drain_trace()
