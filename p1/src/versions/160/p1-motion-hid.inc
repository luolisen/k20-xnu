/* Backboardd already owns the touchscreen event client. Publish three
 * distinct built-in services without delaying input on any sensor, and
 * keep a bounded copy for copyEvent. See pinned Vayu event declarations. */
#include "p1-motion-convert.h"
#include <stdatomic.h>
/* Trial 192: registering the fourth service was followed by a backboardd
 * crash loop on 20F66. Keep SSC lux sampling independent of HID publication. */
#ifndef P1_TEST_ALS_HID
#define P1_TEST_ALS_HID 0
#endif
extern IOHIDEventRef IOHIDEventCreateAccelerometerEvent(CFAllocatorRef,uint64_t,double,double,double,uint32_t);
extern IOHIDEventRef IOHIDEventCreateGyroEvent(CFAllocatorRef,uint64_t,double,double,double,uint32_t);
extern IOHIDEventRef IOHIDEventCreateCompassEvent(CFAllocatorRef,uint64_t,double,double,double,uint32_t);
extern IOHIDEventRef IOHIDEventCreateAmbientLightSensorEvent(CFAllocatorRef,uint64_t,uint32_t,uint32_t);
extern uint32_t IOHIDEventGetType(IOHIDEventRef);
struct p1_hid {
    CFMutableDictionaryRef properties;
    IOHIDServiceClientRef service;
    IOHIDEventRef last;
    _Atomic int64_t interval;
    _Atomic unsigned changes,opened,copies;
    unsigned event,seen,overruns,stale,sent,nonzero,corrected,errors;
    uint64_t last_time,copy_stamp;
};
static struct p1_hid p1_hid[4];
static struct {
    unsigned pairs,unmatched[2],prior[2],raw_min,raw_max,adjusted_min,adjusted_max;
} p1_field_stats;
static unsigned
p1_amplitude(const double v[3])
{
    return (unsigned)(sqrt(v[0]*v[0]+v[1]*v[1]+v[2]*v[2])*1000+.5);
}
static void
p1_field_measure(const struct p1_motion_sample *p,const double adjusted[3])
{
    double raw[3];bool ignored;
    if (!p1_motion_vector(p,2,NULL,raw,&ignored)) return;
    unsigned before=p1_amplitude(raw),after=p1_amplitude(adjusted);
    if (!p1_field_stats.pairs || before<p1_field_stats.raw_min) p1_field_stats.raw_min=before;
    if (!p1_field_stats.pairs || after<p1_field_stats.adjusted_min) p1_field_stats.adjusted_min=after;
    if (before>p1_field_stats.raw_max) p1_field_stats.raw_max=before;
    if (after>p1_field_stats.adjusted_max) p1_field_stats.adjusted_max=after;
    p1_field_stats.pairs++;
}
static pthread_mutex_t p1_hid_lock=PTHREAD_MUTEX_INITIALIZER;
static uint64_t p1_hid_max_age;
static CFTypeRef
p1_hid_property(void *target,void *refcon,IOHIDServiceClientRef service,CFStringRef key)
{
    (void)target;(void)service;
    struct p1_hid *h=refcon;
    if (!key) return NULL;
    if (CFEqual(key,CFSTR("ReportInterval"))) {
        int64_t iv=atomic_load(&h->interval);
        return CFNumberCreate(NULL,kCFNumberSInt64Type,&iv);
    }
    CFTypeRef v=CFDictionaryGetValue(h->properties,key);
    return v?CFRetain(v):NULL;
}
static Boolean
p1_hid_set(void *target,void *refcon,IOHIDServiceClientRef service,CFStringRef key,CFTypeRef value)
{
    (void)target;(void)service;
    struct p1_hid *h=refcon;
    if (key && value && CFEqual(key,CFSTR("ReportInterval")) && CFGetTypeID(value)==CFNumberGetTypeID()) {
        int64_t iv=-1;
        if (!CFNumberGetValue(value,kCFNumberSInt64Type,&iv)) return false;
        atomic_store(&h->interval,iv);
        atomic_fetch_add(&h->changes,1);
    } else if (key && value && CFEqual(key,CFSTR("DeviceOpenedByEventSystem")) && CFGetTypeID(value)==CFBooleanGetTypeID())
        atomic_store(&h->opened,(unsigned)CFBooleanGetValue(value));
    return true;
}
static IOHIDEventRef
p1_hid_copy(void *target,void *refcon,IOHIDServiceClientRef service,uint32_t type,IOHIDEventRef m,uint32_t options)
{
    (void)target;(void)service;(void)m;(void)options;
    struct p1_hid *h=refcon;
    if (type && type!=h->event) return NULL;
    pthread_mutex_lock(&p1_hid_lock);
    IOHIDEventRef event=h->last;
    uint64_t now=mach_absolute_time();
    if (event && h->copy_stamp && now>=h->copy_stamp && now-h->copy_stamp<=p1_hid_max_age)
        CFRetain(event);
    else event=NULL;
    pthread_mutex_unlock(&p1_hid_lock);
    atomic_fetch_add(&h->copies,1);
    return event;
}
static bool
p1_hid_create(IOHIDEventSystemClientRef client,unsigned s)
{
    static const int usages[]={3,9,10,4},events[]={13,20,21,12};
    static const char *const names[]={"Raphael accelerometer","Raphael gyroscope","Raphael magnetometer","Raphael ambient light"};
    static const struct virtual_service_callbacks cb={
        .version=2,.notification=service_notification,.setProperty=p1_hid_set,
        .copyProperty=p1_hid_property,.copyEvent=p1_hid_copy
    };
    struct p1_hid *h=p1_hid+s;
    h->event=events[s];atomic_store(&h->interval,-1);
    CFStringRef name=CFStringCreateWithCString(NULL,names[s],kCFStringEncodingUTF8);
    CFNumberRef page=number(0xff00),usage=number(usages[s]),zero=number(0);
    const void *keys[]={CFSTR("DeviceUsagePage"),CFSTR("DeviceUsage")},*vals[]={page,usage};
    CFDictionaryRef pair=CFDictionaryCreate(NULL,keys,vals,2,&kCFTypeDictionaryKeyCallBacks,&kCFTypeDictionaryValueCallBacks);
    CFArrayRef pairs=CFArrayCreate(NULL,(const void **)&pair,1,&kCFTypeArrayCallBacks);
    CFMutableDictionaryRef d=CFDictionaryCreateMutableCopy(NULL,0,pair);
    CFDictionarySetValue(d,CFSTR("PrimaryUsagePage"),page);
    CFDictionarySetValue(d,CFSTR("PrimaryUsage"),usage);
    CFDictionarySetValue(d,CFSTR("DeviceUsagePairs"),pairs);
    CFDictionarySetValue(d,CFSTR("Built-In"),kCFBooleanTrue);
    CFDictionarySetValue(d,CFSTR("Manufacturer"),CFSTR("Raphael"));
    CFDictionarySetValue(d,CFSTR("Transport"),CFSTR("SPI"));
    CFDictionarySetValue(d,CFSTR("VendorID"),zero);
    CFDictionarySetValue(d,CFSTR("ProductID"),zero);
    CFDictionarySetValue(d,CFSTR("Product"),name);
    if (s==3) CFDictionarySetValue(d,CFSTR("ALSSensorType"),zero);
    CFRelease(page);CFRelease(usage);CFRelease(zero);CFRelease(name);CFRelease(pair);CFRelease(pairs);
    h->properties=d;
    h->service=IOHIDVirtualServiceClientCreateWithCallbacks(client,d,&cb,NULL,h);
    return h->service!=NULL;
}
static void
p1_hid_light(IOHIDEventSystemClientRef client,const struct p1_motion_ring *r,uint64_t now)
{
    struct p1_hid *h=p1_hid+3;
    unsigned count=r->written[3];
    if (!count || count==h->seen) return;
    if (!h->properties && !p1_hid_create(client,3)) {h->errors++;return;}
    if (!h->service) return;
    const struct p1_motion_sample *p=&r->values[3][(count-1)%P1_MOTION_DEPTH];
    double lux=p1_motion_float(p->bits[0]);
    h->seen=count;
    if (!p->quality || p->quality>3 || !p->time || p->time<=h->last_time ||
        p->time>now || !isfinite(lux) || lux<0 || lux>2147483.) {h->errors++;return;}
    IOHIDEventRef event=IOHIDEventCreateAmbientLightSensorEvent(NULL,p->time,(uint32_t)(lux+.5),0);
    if (!event || IOHIDEventGetType(event)!=h->event) {
        if (event) CFRelease(event);
        h->errors++;return;
    }
    IOHIDEventSetIntegerValue(event,FIELD_IS_BUILT_IN,1);
    pthread_mutex_lock(&p1_hid_lock);
    IOHIDEventRef old=h->last;h->last=event;
    pthread_mutex_unlock(&p1_hid_lock);
    if (old) CFRelease(old);
    h->nonzero+=!!IOHIDVirtualServiceClientDispatchEvent(h->service,event);
    h->last_time=p->time;h->sent++;
}
static void
p1_hid_apply(const struct p1_motion_ring *r,unsigned s,uint64_t now,mach_timebase_info_data_t base)
{
    struct p1_hid *h=p1_hid+s;
    if (!h->service) return;
    uint32_t count=r->written[s];
    uint32_t cursor=p1_motion_begin(count,h->seen,&h->overruns);
    while (cursor!=count) {
        const struct p1_motion_sample *p=&r->values[s][cursor++%P1_MOTION_DEPTH];
        if (!p->time || p->time<=h->last_time || p->time>now ||
            now-p->time>(uint64_t)250000000*base.denom/base.numer) {h->stale++;continue;}
        int64_t iv=atomic_load(&h->interval);
        bool dispatch=iv!=0;
        if (iv>0 && iv<0xffffffffLL && h->last_time) {
            uint64_t elapsed=(p->time-h->last_time)*base.numer/base.denom/1000;
            if (elapsed+(s==2?50000u:10000u)<(uint64_t)iv) continue;
        }
        double v[3];bool corrected;
        const struct p1_motion_cal *cal=p1_motion_at(r,s,p->hub);
        if (!p1_motion_vector(p,s,cal,v,&corrected)) {h->errors++;continue;}
        IOHIDEventRef event=(s==0?IOHIDEventCreateAccelerometerEvent:s==1?IOHIDEventCreateGyroEvent:
                            IOHIDEventCreateCompassEvent)(NULL,p->time,v[0],v[1],v[2],0);
        if (!event) {h->errors++;continue;}
        IOHIDEventSetIntegerValue(event,FIELD_IS_BUILT_IN,1);
        pthread_mutex_lock(&p1_hid_lock);
        IOHIDEventRef old=h->last;h->last=event;h->copy_stamp=p->time;
        pthread_mutex_unlock(&p1_hid_lock);
        if (old) CFRelease(old);
        if (dispatch) {
            if (s && !cal) p1_field_stats.unmatched[s-1]++;
            if (corrected && cal->revision!=r->correction[s-1].revision) p1_field_stats.prior[s-1]++;
            if (s==2 && corrected) p1_field_measure(p,v);
            h->nonzero+=!!IOHIDVirtualServiceClientDispatchEvent(h->service,event);
            h->last_time=p->time;h->sent++;h->corrected+=corrected;
        }
    }
    h->seen=count;
}
static void
p1_hid_status(unsigned tick)
{
    for (unsigned s=0;s<3;s++) {
        struct p1_hid *h=p1_hid+s;
        say("P1hid: tick=%u type=%u service=%u opened=%u us=%lld sets=%u copies=%u seen=%u sent=%u nonzero=%u corrected=%u over=%u stale=%u errors=%u\n",
            tick,s+1,h->service!=NULL,atomic_load(&h->opened),(long long)atomic_load(&h->interval),
            atomic_load(&h->changes),atomic_load(&h->copies),h->seen,h->sent,h->nonzero,h->corrected,
            h->overruns,h->stale,h->errors);
    }
}
static void *
p1_hid_worker(void *context)
{
    IOHIDEventSystemClientRef client=context;
    struct p1_motion_ring r;
    mach_timebase_info_data_t base={0};
    pthread_setname_np("Raphael motion HID");
    mach_timebase_info(&base);
    if (!base.numer || !base.denom) {CFRelease(client);return NULL;}
    unsigned ready=0,reads=0,failures=0;
    p1_hid_max_age=(uint64_t)250000000*base.denom/base.numer;
    for (unsigned tick=0;;tick++) {
        size_t size=sizeof(r);
        if (sysctlbyname(P1_MOTION_CTL,&r,&size,NULL,0) || size!=sizeof(r) || r.version!=P1_MOTION_VERSION) {
            if (!failures || !(failures%500)) say("P1hid: wait=%u error=%d\n",tick,errno);
            if (ready && errno==ENXIO) break;
            if (++failures>=6000) break;
            usleep(10000);continue;
        }
        if (!r.online) break;
        reads++;
        uint64_t stamp=mach_absolute_time();
        for (unsigned s=0;s<3;s++) {
            if (!(ready&(1u<<s)) && r.written[s]>=2) {
                bool made=p1_hid_create(client,s);
                ready|=1u<<s;p1_hid[s].seen=r.written[s];
                say("P1hid: make=%u ok=%u\n",s+1,(unsigned)made);
            } else p1_hid_apply(&r,s,stamp,base);
        }
        if (P1_TEST_ALS_HID && ready==7 && p1_hid[0].service && p1_hid[1].service && p1_hid[2].service)
            p1_hid_light(client,&r,stamp);
        if (reads==10 || !(reads%1000)) p1_hid_status(reads);
        usleep(10000);
    }
    p1_hid_status(reads);
    struct p1_hid *light=p1_hid+3;
    say("P1lux: service=%u opened=%u sets=%u copies=%u seen=%u sent=%u nonzero=%u errors=%u\n",
        light->service!=NULL,atomic_load(&light->opened),atomic_load(&light->changes),
        atomic_load(&light->copies),light->seen,light->sent,light->nonzero,light->errors);
    say("P1field: pairs=%u raw_min=%u raw_max=%u adjusted_min=%u adjusted_max=%u gyro_prior=%u mag_prior=%u gyro_missed=%u mag_missed=%u\n",
        p1_field_stats.pairs,p1_field_stats.raw_min,p1_field_stats.raw_max,p1_field_stats.adjusted_min,
        p1_field_stats.adjusted_max,p1_field_stats.prior[0],p1_field_stats.prior[1],p1_field_stats.unmatched[0],
        p1_field_stats.unmatched[1]);
    say("P1hid: done=%u failures=%u mask=%u\n",reads,failures,ready);
    for (unsigned i=0;i<4;i++) if (p1_hid[i].service) {
        IOHIDVirtualServiceClientRemove(p1_hid[i].service);
        pthread_mutex_lock(&p1_hid_lock);
        IOHIDEventRef last=p1_hid[i].last;p1_hid[i].last=NULL;
        pthread_mutex_unlock(&p1_hid_lock);
        if (last) CFRelease(last);
    }
    CFRelease(client);
    return NULL;
}
static void
p1_hid_begin(IOHIDEventSystemClientRef client)
{
    pthread_t worker;
    CFRetain(client);
    int rc=pthread_create(&worker,NULL,p1_hid_worker,client);
    if (rc) CFRelease(client);else pthread_detach(worker);
    say("P1hid: worker=%d\n",rc);
}
