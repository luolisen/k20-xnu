/* RAM diagnostic. Observe public app/layer state on the main thread, never
 * sample a pixel, enumerate albums, set camera properties or drive the UI. */
#import <AVFoundation/AVFoundation.h>
#import <UIKit/UIKit.h>
#import <QuartzCore/QuartzCore.h>
#include <fcntl.h>
#include <mach/mach_time.h>
#include <sys/sysctl.h>
#include <unistd.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
typedef unsigned long long stamp;
static mach_timebase_info_data_t tb;
static int out=-1;
static dispatch_source_t timer;
static stamp now_us(void) {
    return (stamp)(((__uint128_t)mach_absolute_time()*tb.numer)/tb.denom/1000);
}
static BOOL diagnostic(void) {
    char buf[2048]={0};
    size_t size=sizeof(buf)-1;
    if(!getprogname() || strcmp(getprogname(),"Camera") ||
       sysctlbyname("kern.bootargs",buf,&size,NULL,0) || !size || size>=sizeof(buf))return NO;
    unsigned ok=0;
    for(char *s=strtok(buf," ");s;s=strtok(NULL," ")) {
        if(!strncmp(s,"p1_bus=",7) || !strncmp(s,"var_hfs=",8) || !strncmp(s,"loader_return_after=",20))return NO;
        if(!strcmp(s,"ufs_write=0"))ok|=1;
        if(!strcmp(s,"touch_lat=1"))ok|=2;
        if(!strcmp(s,"cam=5"))ok|=4;
        if(!strcmp(s,"cam_session=1"))ok|=8;
    }
    return ok==15;
}
struct Status { unsigned layers,preview,running,visible,presented,capped; };
static void visit(CALayer *v,BOOL parent,unsigned depth,struct Status *s) {
    if(!v || s->capped)return;
    if(depth>=64 || ++s->layers>4096){s->capped=1;return;}
    BOOL visible=parent && !v.hidden && v.opacity>0;
    if([v isKindOfClass:AVCaptureVideoPreviewLayer.class]) {
        s->preview++;
        if(((AVCaptureVideoPreviewLayer *)v).isPreviewing) {
            s->running++;
            if(visible && !CGRectIsEmpty(v.bounds)) {
                s->visible++;
                CALayer *presentation=v.presentationLayer;
                if(presentation && !presentation.hidden && presentation.opacity>0 &&
                   !CGRectIsEmpty(presentation.bounds))s->presented++;
            }
        }
    }
    for(CALayer *child in v.sublayers)visit(child,visible,depth+1,s);
}
static struct Status sample(void) {
    struct Status s={0};
    for(UIScene *scene in UIApplication.sharedApplication.connectedScenes) {
        if(scene.activationState!=UISceneActivationStateForegroundActive ||
           ![scene isKindOfClass:UIWindowScene.class])continue;
        for(UIWindow *win in ((UIWindowScene *)scene).windows) {
            if(!win.hidden && win.alpha>0)visit(win.layer,YES,0,&s);
        }
    }
    return s;
}
static struct Health {
    stamp start,last,next,first,largest,cost,lastOK,discontinuity;
    unsigned ticks,late,stalls,probes,running,visible,presented,miss,capped;
} h;
static unsigned serial;
static BOOL active;
static void report(const char *event,stamp t) {
    char line[480];
    int n=snprintf(line,sizeof(line),"p1camui: %s pid=%d id=%u us=%llu elapsed=%llu ticks=%u max=%llu late=%u stalls=%u probes=%u running=%u visible=%u presented=%u first=%llu missed=%u gap=%llu capped=%u cost=%llu\n",
        event,getpid(),serial,t,t-h.start,h.ticks,h.largest,h.late,h.stalls,h.probes,h.running,h.visible,
        h.presented,h.first,h.miss,h.discontinuity,h.capped,h.cost);
    if(n>0 && n<(int)sizeof(line))(void)write(out,line,(size_t)n);
}
static void step(void) {
    if(!active)return;
    stamp t=now_us(),dt=t-h.last;
    h.ticks++;
    h.last=t;
    if(dt>h.largest)h.largest=dt;
    if(dt>=250000)h.late++;
    if(dt>=1000000)h.stalls++;
    if(t<h.next)return;
    h.next=t+200000;
    struct Status s=sample();
    stamp cost=now_us()-t;
    if(cost>h.cost)h.cost=cost;
    h.probes++;
    h.capped+=s.capped;
    h.running+=s.running!=0;
    h.visible+=s.visible!=0;
    if(h.lastOK && t-h.lastOK>h.discontinuity)h.discontinuity=t-h.lastOK;
    if(s.presented) {
        h.presented++;
        h.lastOK=t;
        if(!h.first){h.first=t-h.start;report("ready",t);}
    } else if(h.first)h.miss++;
    if(h.probes%10==0)report("tick",t);
}
static void start(void) {
    if(active || !UIApplication.sharedApplication || UIApplication.sharedApplication.applicationState!=UIApplicationStateActive)return;
    active=YES;
    stamp t=now_us();
    h=(struct Health){.start=t,.last=t,.next=t};
    serial++;
    report("begin",t);
    timer=dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER,0,0,dispatch_get_main_queue());
    dispatch_source_set_timer(timer,dispatch_time(DISPATCH_TIME_NOW,50*NSEC_PER_MSEC),50*NSEC_PER_MSEC,3*NSEC_PER_MSEC);
    dispatch_source_set_event_handler(timer,^{ @autoreleasepool {step();} });
    dispatch_resume(timer);
}
static void stop(void) {
    if(!active)return;
    stamp t=now_us(),dt=t-h.last;
    if(dt>h.largest)h.largest=dt;
    if(dt>=250000)h.late++;
    if(dt>=1000000)h.stalls++;
    active=NO;
    dispatch_source_cancel(timer);
    timer=nil;
    report("end",t);
}
__attribute__((constructor)) static void install(void) {
    if(!diagnostic() || mach_timebase_info(&tb)!=KERN_SUCCESS || !tb.denom)return;
    out=open("/dev/console",O_WRONLY|O_CLOEXEC);
    if(out<0)return;
    dispatch_async(dispatch_get_main_queue(),^{
        if(![NSBundle.mainBundle.bundleIdentifier isEqualToString:@"com.apple.camera"])return;
        NSNotificationCenter *nc=NSNotificationCenter.defaultCenter;
        [nc addObserverForName:UIApplicationDidBecomeActiveNotification object:nil queue:NSOperationQueue.mainQueue
                    usingBlock:^(__unused NSNotification *note){start();}];
        [nc addObserverForName:UIApplicationWillResignActiveNotification object:nil queue:NSOperationQueue.mainQueue
                    usingBlock:^(__unused NSNotification *note){stop();}];
        [nc addObserverForName:UIApplicationDidEnterBackgroundNotification object:nil queue:NSOperationQueue.mainQueue
                    usingBlock:^(__unused NSNotification *note){stop();}];
        report("installed",now_us());
        start();
    });
}
