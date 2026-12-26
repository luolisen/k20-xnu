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
#include "p1-motion.h"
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
static void observe(unsigned cycle)
{
    CMMotionManager *m=[[CMMotionManager alloc] init];
    struct observations r[4]={0};
    printf("P1cm: cycle=%u accel=%u gyro=%u mag=%u fusion=%u heading=%u frames=%lu\n",cycle,
        (unsigned)m.accelerometerAvailable,(unsigned)m.gyroAvailable,(unsigned)m.magnetometerAvailable,
        (unsigned)m.deviceMotionAvailable,(unsigned)[CLLocationManager headingAvailable],
        (unsigned long)[CMMotionManager availableAttitudeReferenceFrames]);
    m.accelerometerUpdateInterval=.04;m.gyroUpdateInterval=.04;
    m.magnetometerUpdateInterval=.10;m.deviceMotionUpdateInterval=.10;
    [m startAccelerometerUpdates];[m startGyroUpdates];[m startMagnetometerUpdates];
    if (m.deviceMotionAvailable) [m startDeviceMotionUpdates];
    printf("P1cm: start=%u accel=%u gyro=%u mag=%u fusion=%u\n",cycle,(unsigned)m.accelerometerActive,
       (unsigned)m.gyroActive,(unsigned)m.magnetometerActive,(unsigned)m.deviceMotionActive);
    for (unsigned i=0;i<120;i++) @autoreleasepool {
        [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.1]];
        CMAccelerometerData *a=m.accelerometerData;
        CMGyroData *g=m.gyroData;
        CMMagnetometerData *b=m.magnetometerData;
        CMDeviceMotion *f=m.deviceMotion;
        if (a) {CMAcceleration v=a.acceleration;record(r,a.timestamp,v.x,v.y,v.z);}
        if (g) {CMRotationRate v=g.rotationRate;record(r+1,g.timestamp,v.x,v.y,v.z);}
        if (b) {CMMagneticField v=b.magneticField;record(r+2,b.timestamp,v.x,v.y,v.z);}
        if (f) {CMAcceleration v=f.gravity;record(r+3,f.timestamp,v.x,v.y,v.z);}
    }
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
        @autoreleasepool {observe(round+1);}
    }
    printf("P1cm: end=2\n");
    return 0;
}
