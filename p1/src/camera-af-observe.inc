/* camgesture RAM build only. Trace the named 20F66 focus notifications and
 * incoming one-shot focus rectangles. Do not hold clients, sample buffers or
 * notification payloads. Do not change arguments or device return values. */
#include <objc/runtime.h>
#include <CoreGraphics/CGGeometry.h>

typedef void (*p1_note_fn)(const void *,const void *,CFStringRef,const void *,CFDictionaryRef);
typedef int32_t (*p1_add_fn)(const void *,const void *,p1_note_fn,CFStringRef,const void *,uint32_t);
typedef int32_t (*p1_rect_fn)(id,SEL,CGRect,bool,bool,bool,float,float,bool);

static pthread_once_t p1_af_once=PTHREAD_ONCE_INIT;
static p1_rect_fn p1_af_original;
static void p1_af_note(const void *center,const void *cookie,CFStringRef key,
                       const void *sender,CFDictionaryRef payload)
{
    (void)center; (void)cookie; (void)sender; (void)payload;
    const char *name = !key ? NULL :
        CFEqual(key,CFSTR("DidStartFocusOperation")) ? "start" :
        CFEqual(key,CFSTR("DidCompleteFocusOperation")) ? "complete" :
        CFEqual(key,CFSTR("DidCancelFocusOperation")) ? "cancel" : NULL;
    if (name) say("P1 focus notification: event=%s us=%.0f",name,camera_interval_ms(0,mach_absolute_time())*1000);
}

static int32_t p1_af_rect(id obj,SEL op,CGRect rect,bool restrict_to_rect,bool continuous,
                          bool smooth,float near,float far,bool overscan)
{
    double us=camera_interval_ms(0,mach_absolute_time())*1000;
    int32_t rc=p1_af_original(obj,op,rect,restrict_to_rect,continuous,smooth,near,far,overscan);
    say("P1 focus ingress: continuous=%d roi=%.5f,%.5f,%.5f,%.5f restrict=%d overscan=%d rc=%d us=%.0f",
        continuous,rect.origin.x,rect.origin.y,rect.size.width,rect.size.height,restrict_to_rect,overscan,rc,us);
    return rc;
}
static void p1_af_observe(void)
{
    const void *(*get_center)(void)=dlsym(RTLD_DEFAULT,"CMNotificationCenterGetDefaultLocalCenter");
    p1_add_fn add=dlsym(RTLD_DEFAULT,"CMNotificationCenterAddListener");
    const void *center=get_center?get_center():NULL;
    CFStringRef cookie=CFSTR("kg.edu.alan.k20.camera.af.observer");
    if (center && add) {
        CFStringRef names[]={CFSTR("DidStartFocusOperation"),CFSTR("DidCompleteFocusOperation"),
                             CFSTR("DidCancelFocusOperation")};
        int count=0;
        for(unsigned i=0;i<3;i++)if(!add(center,cookie,p1_af_note,names[i],NULL,0))count++;
        say("P1 focus observer: listeners=%d",count);
    } else say("P1 focus observer: no center");
    Class device=objc_getClass("BWFigVideoCaptureDevice");
    SEL op=sel_registerName("setFocusModeAutoWithRect:restrictToRect:continuous:smooth:rangeRestrictionNear:rangeRestrictionFar:isFocusRectInOverscanSpace:");
    Method m=device?class_getInstanceMethod(device,op):NULL;
    const void *(*cache)(size_t *)=dlsym(RTLD_DEFAULT,"_dyld_get_shared_cache_range");
    size_t len=0;
    uintptr_t base=cache?(uintptr_t)cache(&len):0;
    IMP imp=m?method_getImplementation(m):NULL;
    const uintptr_t offset=0x1a214bdd8UL-0x180000000UL;
    if(!base || !imp || len<=offset || (uintptr_t)imp-base!=offset || method_getNumberOfArguments(m)!=9){
        say("P1 focus observer: no matching device method");
        return;
    }
    char type[128];
    method_getReturnType(m,type,sizeof(type));
    bool ok=!strcmp(type,"i");
    const char *expected[]={"@",":","{CGRect={CGPoint=dd}{CGSize=dd}}","B","B","B","f","f","B"};
    for(unsigned i=0;i<9;i++){
        method_getArgumentType(m,i,type,sizeof(type));
        if(strcmp(type,expected[i]))ok=false;
    }
    if (!ok) {
        say("P1 focus observer: signature not matched %s",method_getTypeEncoding(m));
        return;
    }
    p1_af_original=(p1_rect_fn)imp;
    method_setImplementation(m,(IMP)p1_af_rect);
    say("P1 focus observer: device ingress enabled");
}
