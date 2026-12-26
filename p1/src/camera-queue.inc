/* 20F66 RAM preview diagnostics only. The image queue maintains its own
 * display history. Read its last non-extrapolated PTS immediately before
 * forwarding an input. No image, buffer address or client object is saved. */
#include <objc/runtime.h>
#include <stdatomic.h>
typedef void (*p1_render_fn)(id,SEL,CMSampleBufferRef,id);
typedef void (*p1_drop_fn)(id,SEL,id,id);
typedef CMTime (*p1_history_fn)(id,SEL,uint64_t,bool);
static p1_render_fn p1_sink_render;
static p1_drop_fn p1_sink_drop;
static p1_history_fn p1_sink_history;
static SEL p1_sink_query;
static uint64_t (*p1_sink_uptime)(void);
static pthread_once_t p1_sink_once=PTHREAD_ONCE_INIT;
static _Atomic unsigned long long p1_sink_serial;
/* Compare identities only. Retain no object and never report addresses. */
static _Atomic uintptr_t p1_previous_sink;

static long long p1_sink_pts(CMTime pts)
{
    if(!CMTIME_IS_NUMERIC(pts) || pts.epoch || pts.value<0 || pts.timescale<=0)return -1;
    CMTime v=CMTimeConvertScale(pts,1000000,kCMTimeRoundingMethod_Default);
    return CMTIME_IS_NUMERIC(v) && v.value>=0 ? (long long)v.value : -1;
}
static void p1_queue_render(id obj,SEL op,CMSampleBufferRef sample,id input)
{
    unsigned long long n=atomic_fetch_add_explicit(&p1_sink_serial,1,memory_order_relaxed)+1;
    uint64_t a=mach_absolute_time();
    unsigned changed=atomic_exchange_explicit(&p1_previous_sink,(uintptr_t)obj,memory_order_relaxed)!=(uintptr_t)obj;
    long long pts=sample?p1_sink_pts(CMSampleBufferGetPresentationTimeStamp(sample)):-1;
    long long displayed=p1_sink_pts(p1_sink_history(obj,p1_sink_query,p1_sink_uptime(),false));
    uint64_t b=mach_absolute_time();
    p1_sink_render(obj,op,sample,input);
    uint64_t c=mach_absolute_time();
    say("P1sink: frame n=%llu us=%.0f pts=%lld display=%lld query=%.0f render=%.0f changed=%u",
        n,camera_interval_ms(0,a)*1000,pts,displayed,camera_interval_ms(a,b)*1000,camera_interval_ms(b,c)*1000,changed);
}
static void p1_queue_drop(id obj,SEL op,id sample,id input)
{
    unsigned long long n=atomic_fetch_add_explicit(&p1_sink_serial,1,memory_order_relaxed)+1;
    uint64_t a=mach_absolute_time();
    p1_sink_drop(obj,op,sample,input);
    say("P1sink: drop n=%llu us=%.0f",n,camera_interval_ms(0,a)*1000);
}
static bool p1_sink_match(Method m,uintptr_t base,size_t len,uintptr_t vm,const char *sig)
{
    uintptr_t off=vm-0x180000000UL;
    if(!m || off>=len || (uintptr_t)method_getImplementation(m)-base!=off)return false;
    const char *actual=method_getTypeEncoding(m);
    return actual && !strcmp(actual,sig);
}
static void p1_sink_install(void)
{
    const void *(*cache)(size_t *)=dlsym(RTLD_DEFAULT,"_dyld_get_shared_cache_range");
    size_t len=0;
    uintptr_t base=cache?(uintptr_t)cache(&len):0;
    Class sink=objc_getClass("BWImageQueueSinkNode");
    SEL render=sel_registerName("renderSampleBuffer:forInput:");
    SEL drop=sel_registerName("handleDroppedSample:forInput:");
    p1_sink_query=sel_registerName("previewPTSDisplayedAtHostTime:allowingExtrapolation:");
    Method a=sink?class_getInstanceMethod(sink,render):NULL;
    Method b=sink?class_getInstanceMethod(sink,drop):NULL;
    Method c=sink?class_getInstanceMethod(sink,p1_sink_query):NULL;
    p1_sink_uptime=dlsym(RTLD_DEFAULT,"FigGetUpTime");
    uintptr_t clock_offset=0x1915f7224UL-0x180000000UL;
    if(!base || !p1_sink_uptime || len<=clock_offset || (uintptr_t)p1_sink_uptime-base!=clock_offset ||
        !p1_sink_match(a,base,len,0x1a1eb16e0UL,"v32@0:8^{opaqueCMSampleBuffer=}16@24") ||
        !p1_sink_match(b,base,len,0x1a215a0e8UL,"v32@0:8@16@24") ||
        !p1_sink_match(c,base,len,0x1a2159bd4UL,"{?=qiIq}28@0:8Q16B24")){
        say("P1sink: unavailable");
        return;
    }
    p1_sink_render=(p1_render_fn)method_getImplementation(a);
    p1_sink_drop=(p1_drop_fn)method_getImplementation(b);
    p1_sink_history=(p1_history_fn)method_getImplementation(c);
    method_setImplementation(b,(IMP)p1_queue_drop);
    method_setImplementation(a,(IMP)p1_queue_render);
    say("P1sink: ready methods=3 extrapolate=0");
}
