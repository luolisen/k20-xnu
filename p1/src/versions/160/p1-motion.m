/* Native CoreMotion consumer. Only report counts and errors. No location,
 * device ID, image, raw movement, or calibration data is logged. */
#import <Foundation/Foundation.h>
#import <CoreMotion/CoreMotion.h>
#import <CoreLocation/CoreLocation.h>
#include <sys/sysctl.h>
#include <stdio.h>
#include <errno.h>
#include <unistd.h>
#include <stdint.h>
#include <math.h>
#include "p1-bearing.h"
#include <mach/mach_time.h>
#include <objc/runtime.h>
#include <objc/message.h>
#include <dlfcn.h>
struct observations {
    unsigned valid,changes,invalid,backwards;
    double previous,x,y,z;
};
static void record(struct observations *s,double t,double x,double y,double z)
{
    if (!isfinite(t) || !isfinite(x) || !isfinite(y) || !isfinite(z) || t<=0) {s->invalid++;return;}
    if (s->previous==t) return;
    if (s->previous>t) {s->backwards++;return;}
    s->changes+=s->valid && (s->x!=x || s->y!=y || s->z!=z);
    s->valid++;s->previous=t;s->x=x;s->y=y;s->z=z;
}
/* No calls to request location authorization or geographic updates.
 * The main queue and the main run loop serialize callbacks and reports. */
@interface P1Listener : NSObject <CLLocationManagerDelegate> {
@public
    struct observations heading,fused;
    unsigned clEvents,clErrors,clRejected,cmEvents,cmErrors,cmHeading,cmCalibrated;
    NSInteger clCode,cmCode;
}
@end
@implementation P1Listener
- (void)locationManager:(CLLocationManager *)manager didUpdateHeading:(CLHeading *)h
{
    (void)manager;
    clEvents++;
    if (!h || !isfinite(h.headingAccuracy) || h.headingAccuracy<0 ||
        !isfinite(h.magneticHeading) || h.magneticHeading<0 || h.magneticHeading>=360) {
        clRejected++;return;
    }
    record(&heading,h.timestamp.timeIntervalSince1970,h.magneticHeading,0,0);
}
- (void)locationManager:(CLLocationManager *)manager didFailWithError:(NSError *)error
{
    (void)manager;clErrors++;clCode=error.code;
}
- (BOOL)locationManagerShouldDisplayHeadingCalibration:(CLLocationManager *)manager
{
    (void)manager;return NO;
}
- (void)receiveMotion:(CMDeviceMotion *)d error:(NSError *)error
{
    if (error) {cmErrors++;cmCode=error.code;}
    if (!d) return;
    cmEvents++;
    CMAcceleration v=d.gravity;
    CMQuaternion q=d.attitude.quaternion;
    double norm=q.x*q.x+q.y*q.y+q.z*q.z+q.w*q.w;
    double gravity=v.x*v.x+v.y*v.y+v.z*v.z;
    if (!isfinite(norm) || !isfinite(gravity) || fabs(norm-1)>.01 || fabs(gravity-1)>.05) {
        fused.invalid++;return;
    }
    record(&fused,d.timestamp,v.x,v.y,v.z);
    if (isfinite(d.heading) && d.heading>=0 && d.heading<360) cmHeading++;
    if (d.magneticField.accuracy!=CMMagneticFieldCalibrationAccuracyUncalibrated) cmCalibrated++;
}
@end

static double real32(uint32_t word)
{
    float f;
    memcpy(&f,&word,sizeof(f));return f;
}
struct attitude_stats {
    unsigned seen,valid,rejected,changes,lost,projectable;
    uint64_t last;
    double previous[4];
};
struct comparisons {
    uint64_t previous;
    unsigned used,matched,available,missing,vertical;
    double max_alignment,max_separation,sum_alignment,sum_separation;
};
static void compare_bearing(const struct p1_motion_ring *r,struct comparisons *c)
{
    mach_timebase_info_data_t tb;
    struct p1_bearing b;
    if (mach_timebase_info(&tb) || !tb.numer ||
        !p1_compass_snapshot(r,mach_absolute_time(),(uint64_t)350000000*tb.denom/tb.numer,&b)) {
        c->missing++;return;
    }
    if (b.hub==c->previous) return;
    c->previous=b.hub;c->used++;
    if (b.heading<0) c->vertical++;else c->available++;
    if (b.alignment>=0 && b.separation>=0) {
        c->matched++;c->sum_alignment+=b.alignment;c->sum_separation+=b.separation;
        c->max_alignment=fmax(b.alignment,c->max_alignment);
        c->max_separation=fmax(b.separation,c->max_separation);
    }
}
static void launch_compass(void)
{
    /* 20F66 carries the class and selector. Validate the actual BOOL/ID
     * signature before making the single explicit application request. */
    @autoreleasepool {
        Class cls=NSClassFromString(@"LSApplicationWorkspace");
        SEL shared=NSSelectorFromString(@"defaultWorkspace");
        SEL open=NSSelectorFromString(@"openApplicationWithBundleID:");
        Method getter=class_getClassMethod(cls,shared),action=class_getInstanceMethod(cls,open);
        char a[20]={0},b[20]={0},c[20]={0};
        if (getter && action) {
            method_getReturnType(getter,a,sizeof(a));method_getReturnType(action,b,sizeof(b));
            method_getArgumentType(action,2,c,sizeof(c));
        }
        BOOL ok=getter && action && method_getNumberOfArguments(getter)==2 && method_getNumberOfArguments(action)==3 &&
            !strcmp(a,@encode(id)) && (!strcmp(b,@encode(BOOL)) || !strcmp(b,"c")) && !strcmp(c,@encode(id));
        id ws=ok?((id (*)(id,SEL))objc_msgSend)((id)cls,shared):nil;
        BOOL requested=ws && ((BOOL (*)(id,SEL,id))objc_msgSend)(ws,open,@"com.apple.compass");
        printf("P1launch: workspace=%u signature=%u requested=%u\n",cls!=Nil,(unsigned)ok,(unsigned)requested);
    }
}
static void inspect_firmware(struct attitude_stats stats[2],struct comparisons *c)
{
    struct p1_motion_ring r;
    size_t n=sizeof(r);
    if (sysctlbyname(P1_MOTION_CTL,&r,&n,NULL,0) || n!=sizeof(r) || r.version!=P1_MOTION_VERSION || !r.online) return;
    compare_bearing(&r,c);
    for (unsigned i=0;i<2;i++) {
        struct attitude_stats *a=stats+i;
        unsigned count=r.rotated[i];
        if (count-a->seen>P1_MOTION_DEPTH) {a->lost+=count-a->seen-P1_MOTION_DEPTH;a->seen=count-P1_MOTION_DEPTH;}
        while (a->seen!=count) {
            const struct p1_motion_rotation *s=&r.rotation[i][a->seen++%P1_MOTION_DEPTH];
            double q[4],mag=0,dot=0;
            for (unsigned j=0;j<4;j++) {
                q[j]=real32(s->xyzw[j]);mag+=q[j]*q[j];dot+=q[j]*a->previous[j];
            }
            if (!s->time || s->hub<=a->last || !s->quality || s->quality>3 || !isfinite(mag) || fabs(mag-1)>.01) {
                a->rejected++;continue;
            }
            mag=sqrt(mag);
            if (a->valid && fabs(dot/mag)<1-1e-10) a->changes++;
            for (unsigned j=0;j<4;j++) a->previous[j]=q[j]/mag;
            a->last=s->hub;a->valid++;
            /* ENU projection of the phone's long (+Y) axis. A phone
             * standing vertically has an unstable bearing on this axis. */
            double east=2*(q[0]*q[1]-q[2]*q[3]),north=1-2*(q[0]*q[0]+q[2]*q[2]);
            if (!i && east*east+north*north>.01) a->projectable++;
        }
    }
}
static void observe(unsigned cycle,const struct p1_motion_ring *initial)
{
    CMMotionManager *m=[[CMMotionManager alloc] init];
    struct observations r[4]={0};struct comparisons c={0};
    struct attitude_stats stats[2]={{.seen=initial->rotated[0]},{.seen=initial->rotated[1]}};
    CLLocationManager *cl=[[CLLocationManager alloc] init];
    P1Listener *listener=[[P1Listener alloc] init];
    cl.delegate=listener;cl.headingFilter=kCLHeadingFilterNone;
    bool available=[CLLocationManager headingAvailable];
    CMAttitudeReferenceFrame frame=cycle==1?CMAttitudeReferenceFrameXArbitraryZVertical:
        CMAttitudeReferenceFrameXMagneticNorthZVertical;
    bool supported=([CMMotionManager availableAttitudeReferenceFrames]&frame)!=0;
    printf("P1cm: cycle=%u accel=%u gyro=%u mag=%u fusion=%u heading=%u frames=%lu\n",cycle,
        (unsigned)m.accelerometerAvailable,(unsigned)m.gyroAvailable,(unsigned)m.magnetometerAvailable,
        (unsigned)m.deviceMotionAvailable,(unsigned)[CLLocationManager headingAvailable],
        (unsigned long)[CMMotionManager availableAttitudeReferenceFrames]);
    m.accelerometerUpdateInterval=.04;m.gyroUpdateInterval=.04;
    m.magnetometerUpdateInterval=.10;m.deviceMotionUpdateInterval=.10;
    [m startAccelerometerUpdates];[m startGyroUpdates];[m startMagnetometerUpdates];
    if (m.deviceMotionAvailable && supported) {
        [m startDeviceMotionUpdatesUsingReferenceFrame:frame toQueue:NSOperationQueue.mainQueue
            withHandler:^(CMDeviceMotion *data,NSError *error) { [listener receiveMotion:data error:error]; }];
    }
    if (available) [cl startUpdatingHeading];
    printf("P1cm: start=%u accel=%u gyro=%u mag=%u fusion=%u\n",cycle,(unsigned)m.accelerometerActive,
       (unsigned)m.gyroActive,(unsigned)m.magnetometerActive,(unsigned)m.deviceMotionActive);
    for (unsigned i=0;i<120;i++) @autoreleasepool {
        [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.1]];
        CMAccelerometerData *a=m.accelerometerData;
        CMGyroData *g=m.gyroData;
        CMMagnetometerData *b=m.magnetometerData;
        inspect_firmware(stats,&c);
        if (a) {CMAcceleration v=a.acceleration;record(r,a.timestamp,v.x,v.y,v.z);}
        if (g) {CMRotationRate v=g.rotationRate;record(r+1,g.timestamp,v.x,v.y,v.z);}
        if (b) {CMMagneticField v=b.magneticField;record(r+2,b.timestamp,v.x,v.y,v.z);}

    }
    [cl stopUpdatingHeading];cl.delegate=nil;
    printf("P1heading: cycle=%u requested=%u events=%u samples=%u changes=%u rejected=%u invalid=%u backwards=%u errors=%u last=%ld\n",
        cycle,(unsigned)available,listener->clEvents,listener->heading.valid,listener->heading.changes,listener->clRejected,
        listener->heading.invalid,listener->heading.backwards,listener->clErrors,(long)listener->clCode);
    printf("P1att: cycle=%u frame=%lu supported=%u active=%u events=%u heading=%u calibrated=%u errors=%u last=%ld\n",
        cycle,(unsigned long)frame,(unsigned)supported,(unsigned)m.deviceMotionActive,listener->cmEvents,
        listener->cmHeading,listener->cmCalibrated,listener->cmErrors,(long)listener->cmCode);
    for (unsigned i=0;i<2;i++)
        printf("P1att: firmware=%u type=%u samples=%u changes=%u rejected=%u lost=%u projected=%u\n",
            cycle,i+9,stats[i].valid,stats[i].changes,stats[i].rejected,stats[i].lost,stats[i].projectable);
    printf("P1bearing: cycle=%u used=%u available=%u vertical=%u matched=%u missing=%u tilt_avg=%u tilt_max=%u delta_avg=%u delta_max=%u\n",
        cycle,c.used,c.available,c.vertical,c.matched,c.missing,
        c.matched?(unsigned)lround(100*c.sum_alignment/c.matched):0,(unsigned)lround(100*c.max_alignment),
        c.matched?(unsigned)lround(100*c.sum_separation/c.matched):0,(unsigned)lround(100*c.max_separation));
    r[3]=listener->fused;
    [m stopDeviceMotionUpdates];[m stopMagnetometerUpdates];[m stopGyroUpdates];[m stopAccelerometerUpdates];
    for (unsigned s=0;s<4;s++)
        printf("P1cm: result=%u type=%u samples=%u changes=%u invalid=%u backwards=%u\n",
            cycle,s+1,r[s].valid,r[s].changes,r[s].invalid,r[s].backwards);
}
int main(void)
{
    setvbuf(stdout,NULL,_IOLBF,0);
    printf("P1cm: begin=1\n");
    struct p1_motion_ring r;
    for (unsigned round=0;round<2;round++) {
        bool ready=false;
        for (unsigned i=0;i<660;i++) {
            size_t n=sizeof(r);
            if (!sysctlbyname(P1_MOTION_CTL,&r,&n,NULL,0) && n==sizeof(r) && r.version==P1_MOTION_VERSION) {
                if (!r.online) break;
                if (r.written[0]>=(round?3500u:1800u) || i>=580) {ready=true;break;}
            } else if (i%100==0) printf("P1cm: wait=%u error=%d\n",i,errno);
            usleep(100000);
        }
        if (!ready) {printf("P1cm: unavailable=%u\n",round+1);return 2;}
        printf("P1cm: source=%u accel=%u gyro=%u mag=%u light=%u prox=%u\n",round+1,
            r.written[0],r.written[1],r.written[2],r.written[3],r.written[4]);
        @autoreleasepool {observe(round+1,&r);}
    }
    printf("P1cm: end=2\n");
    launch_compass();
    return 0;
}
