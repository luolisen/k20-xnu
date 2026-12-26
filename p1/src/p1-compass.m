/* Process-scoped compatibility for 20F66 Compass. The app retains its own
 * CMMotionManager and subscription. Preserve any original sample. Only
 * fill an empty magnetic-north pull with fresh Raphael sensor data. */
#import <Foundation/Foundation.h>
#import <CoreMotion/CoreMotion.h>
#import <CoreLocation/CoreLocation.h>
#include <dispatch/dispatch.h>
#include <mach/mach_time.h>
#include <objc/runtime.h>
#include <sys/sysctl.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdatomic.h>
#include <unistd.h>
#include "p1-bearing.h"
#include "store-av-profile.h"

static int logfd=-1;
static mach_timebase_info_data_t scale;
static _Atomic unsigned pulls,originals,disabled,reading_errors,incomplete,served,distinct;
static _Atomic unsigned gravity_reads,heading_reads,field_reads,magnetic,frame_mask,started,stopped;
static _Atomic uint64_t last_stamp;
static _Atomic int last_error;

@interface P1Attitude : CMAttitude {
@public CMQuaternion value;
}
@end
@implementation P1Attitude
- (id)copyWithZone:(NSZone *)zone {
    (void)zone;P1Attitude *a=[P1Attitude alloc];a->value=value;return a;
}
- (CMQuaternion)quaternion {return value;}
- (CMRotationMatrix)rotationMatrix {
    double x=value.x,y=value.y,z=value.z,w=value.w;
    /* Reference basis vectors expressed in handset coordinates. */
    return (CMRotationMatrix){
        1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-w*y),
        2*(x*y-w*z),1-2*(x*x+z*z),2*(y*z+w*x),
        2*(x*z+w*y),2*(y*z-w*x),1-2*(x*x+y*y)};
}
- (double)roll { CMRotationMatrix r=self.rotationMatrix;return atan2(-r.m13,r.m33); }
- (double)pitch { CMRotationMatrix r=self.rotationMatrix;return asin(fmax(-1,fmin(1,r.m23))); }
- (double)yaw { CMRotationMatrix r=self.rotationMatrix;return atan2(-r.m21,r.m22); }
- (void)multiplyByInverseOfAttitude:(CMAttitude *)other {
    CMQuaternion p=other.quaternion,q=value;
    double length=p.x*p.x+p.y*p.y+p.z*p.z+p.w*p.w;
    if (!isfinite(length) || length<1e-12) return;
    value=(CMQuaternion){
        (p.w*q.x-p.x*q.w-p.y*q.z+p.z*q.y)/length,
        (p.w*q.y+p.x*q.z-p.y*q.w-p.z*q.x)/length,
        (p.w*q.z-p.x*q.y+p.y*q.x-p.z*q.w)/length,
        (p.w*q.w+p.x*q.x+p.y*q.y+p.z*q.z)/length};
}
@end
@interface P1DeviceMotion : CMDeviceMotion {
@public struct p1_bearing reading;
}
@end
@implementation P1DeviceMotion
- (id)copyWithZone:(NSZone *)zone { (void)zone;return self; }
- (NSTimeInterval)timestamp {return (double)reading.time*scale.numer/scale.denom/1e9;}
- (CMAttitude *)attitude {
    P1Attitude *a=[P1Attitude alloc];
    a->value=(CMQuaternion){reading.q[0],reading.q[1],reading.q[2],reading.q[3]};return a;
}
- (CMAcceleration)gravity {
    atomic_fetch_add(&gravity_reads,1);
    return (CMAcceleration){reading.g[0],reading.g[1],reading.g[2]};
}
- (CMAcceleration)userAcceleration {
    return (CMAcceleration){reading.acceleration[0]-reading.g[0],reading.acceleration[1]-reading.g[1],
        reading.acceleration[2]-reading.g[2]};
}
- (CMRotationRate)rotationRate {
    return (CMRotationRate){reading.rotation[0],reading.rotation[1],reading.rotation[2]};
}
- (CMCalibratedMagneticField)magneticField {
    atomic_fetch_add(&field_reads,1);
    CMCalibratedMagneticField f={{reading.field[0],reading.field[1],reading.field[2]},
        (CMMagneticFieldCalibrationAccuracy)((int)reading.calibration-1)};
    return f;
}
- (int)magneticFieldCalibrationLevel {return (int)reading.calibration-1;}
- (double)heading {
    atomic_fetch_add(&heading_reads,1);
    return reading.heading;
}
@end

static CMDeviceMotion *(*get_original)(CMMotionManager *,SEL);
static void (*start_original)(CMMotionManager *,SEL,CMAttitudeReferenceFrame);
static void (*stop_original)(CMMotionManager *,SEL);
static char subscription;
static void begin_frame(CMMotionManager *manager,SEL action,CMAttitudeReferenceFrame frame)
{
    start_original(manager,action,frame);
    objc_setAssociatedObject(manager,&subscription,@(frame),OBJC_ASSOCIATION_RETAIN);
    atomic_fetch_add(&started,1);
    if (frame<=15) atomic_fetch_or(&frame_mask,(unsigned)frame);
}
static void end_frame(CMMotionManager *manager,SEL action)
{
    objc_setAssociatedObject(manager,&subscription,nil,OBJC_ASSOCIATION_RETAIN);
    atomic_fetch_add(&stopped,1);stop_original(manager,action);
}
static CMDeviceMotion *read_motion(CMMotionManager *manager,SEL action)
{
    atomic_fetch_add(&pulls,1);
    CMDeviceMotion *native=get_original(manager,action);
    if (native) {atomic_fetch_add(&originals,1);return native;}
    NSNumber *request=objc_getAssociatedObject(manager,&subscription);
    if (request.unsignedLongValue!=CMAttitudeReferenceFrameXMagneticNorthZVertical) {
        atomic_fetch_add(&disabled,1);return nil;
    }
    struct p1_motion_ring r;
    size_t n=sizeof(r);
    if (sysctlbyname(P1_MOTION_CTL,&r,&n,NULL,0) || n!=sizeof(r)) {
        atomic_store(&last_error,errno);atomic_fetch_add(&reading_errors,1);return nil;
    }
    struct p1_bearing b;
    const uint64_t max_age=(uint64_t)350000000*scale.denom/scale.numer;
    if (!p1_compass_snapshot(&r,mach_absolute_time(),max_age,&b)) {
        atomic_fetch_add(&incomplete,1);return nil;
    }
    if (b.heading>=0) atomic_fetch_add(&magnetic,1);
    if (atomic_exchange(&last_stamp,b.hub)!=b.hub) atomic_fetch_add(&distinct,1);
    atomic_fetch_add(&served,1);
    P1DeviceMotion *d=[P1DeviceMotion alloc];d->reading=b;return d;
}

static bool method_matches(Method m,const char *result,const char *extra)
{
    if (!m || method_getNumberOfArguments(m)!=(extra?3u:2u)) return false;
    char t[64]={0};method_getReturnType(m,t,sizeof(t));
    if (strcmp(t,result)) return false;
    if (extra) {method_getArgumentType(m,2,t,sizeof(t));if (strcmp(t,extra)) return false;}
    return true;
}
static void report(unsigned tick)
{
    dprintf(logfd,"P1bridge: tick=%u start=%u stop=%u frames=%u pulls=%u native=%u disabled=%u io=%u last=%d gap=%u served=%u distinct=%u magnetic=%u\n",
        tick,started,stopped,frame_mask,pulls,originals,disabled,reading_errors,last_error,incomplete,served,distinct,magnetic);
    dprintf(logfd,"P1bridge: consumed=%u heading=%u gravity=%u field=%u\n",tick,heading_reads,gravity_reads,field_reads);
}
__attribute__((constructor)) static void install(void)
{
    if (!getprogname() || strcmp(getprogname(),"Compass")) return;
    char args[1024]={0};size_t n=sizeof(args)-1;
    if (sysctlbyname("kern.bootargs",args,&n,NULL,0) || !n || n>=sizeof(args)) return;
    if (!p1_store_av_running()) return;
    unsigned allowed=0;
    for (char *ctx=NULL,*f=strtok_r(args," ",&ctx);f;f=strtok_r(NULL," ",&ctx)) {
        #ifdef P1_STORE_SENSE
        if (!strcmp(f,"p1_slpi=12")) allowed|=1;
#else
        if (!strcmp(f,"p1_slpi=11")) allowed|=1;
#endif
        if (!strcmp(f,"ufs_write=0")) allowed|=2;
    }
    if (allowed!=3 || mach_timebase_info(&scale) || !scale.numer || !scale.denom) return;
    logfd=open("/dev/console",O_WRONLY|O_CLOEXEC);
    @autoreleasepool {
        if (![[NSBundle mainBundle].bundleIdentifier isEqualToString:@"com.apple.compass"]) return;
        Class cls=CMMotionManager.class;
        Method get=class_getInstanceMethod(cls,@selector(deviceMotion));
        Method start=class_getInstanceMethod(cls,@selector(startDeviceMotionUpdatesUsingReferenceFrame:));
        Method stop=class_getInstanceMethod(cls,@selector(stopDeviceMotionUpdates));
        bool ok=method_matches(get,@encode(id),NULL) &&
            method_matches(start,@encode(void),@encode(CMAttitudeReferenceFrame)) &&
            method_matches(stop,@encode(void),NULL);
        dprintf(logfd,"P1bridge: ready=%u uid=%u\n",ok,getuid());
        if (!ok) return;
        get_original=(void *)method_getImplementation(get);
        start_original=(void *)method_getImplementation(start);
        stop_original=(void *)method_getImplementation(stop);
        method_setImplementation(start,(IMP)begin_frame);
        method_setImplementation(stop,(IMP)end_frame);
        method_setImplementation(get,(IMP)read_motion);
        for (unsigned t=1;t<=600;t+=(t==1?4:t<100?5:20))
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW,(int64_t)t*NSEC_PER_SEC),
                dispatch_get_main_queue(),^{report(t);});
    }
}
