/* Raphael geomag_rv, expressed in the magnetic CoreMotion frame.
 * The device's +Y points to the top edge. No location or declination. */
#ifndef P1_BEARING_H
#define P1_BEARING_H
#include "p1-motion-convert.h"
#define P1_DEGREES 57.2957795130823208768
struct p1_bearing {
    uint64_t time,hub;
    unsigned calibration,source;
    double q[4],g[3],acceleration[3],rotation[3],field[3];
    double heading,independent,separation,alignment;
};
static inline double p1_norm3(const double a[3])
{
    return sqrt(a[0]*a[0]+a[1]*a[1]+a[2]*a[2]);
}
static inline double p1_bearing_deg(double east,double north)
{
    if (!isfinite(east) || !isfinite(north) || east*east+north*north<.01) return -1;
    double angle=atan2(east,north)*P1_DEGREES;
    return angle<0 ? fmod(angle+360,360):angle;
}
static inline double p1_wrap_distance(double a,double b)
{
    return fabs(remainder(a-b,360));
}
static inline bool p1_compass_pose(const struct p1_motion_rotation *rotation,struct p1_bearing *out)
{
    if (!rotation || !out || !rotation->time || !rotation->hub || !rotation->quality || rotation->quality>3) return false;
    double f[4],norm=0;
    for (unsigned i=0;i<4;i++) {
        f[i]=p1_motion_float(rotation->xyzw[i]);
        norm+=f[i]*f[i];
    }
    if (!isfinite(norm) || fabs(norm-1)>.01) return false;
    norm=sqrt(norm);
    double x=f[0]/norm,y=f[1]/norm,z=f[2]/norm,w=f[3]/norm;
    out->source=rotation->quality;out->time=rotation->time;out->hub=rotation->hub;
    /* Rows of device -> east, north, up. The third row gives the
     * phone-frame components of up. CoreMotion gravity points down. */
    out->g[0]=-2*(x*z-y*w);
    out->g[1]=-2*(y*z+x*w);
    out->g[2]=2*(x*x+y*y)-1;
    out->heading=p1_bearing_deg(2*(x*y-z*w),1-2*(x*x+z*z));
    /* ENU -> north, west, up is a -90 degree left multiplication. */
    const double inv_sqrt2=.7071067811865475244;
    out->q[0]=(x+y)*inv_sqrt2;out->q[1]=(y-x)*inv_sqrt2;
    out->q[2]=(z-w)*inv_sqrt2;out->q[3]=(w+z)*inv_sqrt2;
    return true;
}
static inline void p1_compass_compare(struct p1_bearing *p)
{
    double f=p1_norm3(p->field),a=p1_norm3(p->acceleration);
    p->independent=p->separation=p->alignment=-1;
    if (!isfinite(f) || !isfinite(a) || f<1e-6 || a<1e-6) return;
    double dot=0,u[3],east[3];
    for (unsigned i=0;i<3;i++) {
        u[i]=-p->acceleration[i]/a;
        dot-=u[i]*p->g[i];
    }
    p->alignment=acos(fmax(-1,fmin(1,dot)))*P1_DEGREES;
    for (unsigned i=0;i<3;i++) {
        unsigned j=(i+1)%3,k=(i+2)%3;
        east[i]=p->field[j]*u[k]-p->field[k]*u[j];
    }
    double horizontal=p1_norm3(east);
    if (!isfinite(horizontal) || horizontal<.01*f) return;
    for (unsigned i=0;i<3;i++) east[i]/=horizontal;
    p->independent=p1_bearing_deg(east[1],u[2]*east[0]-u[0]*east[2]);
    if (p->independent>=0 && p->heading>=0) p->separation=p1_wrap_distance(p->independent,p->heading);
}
static inline bool
p1_compass_snapshot(const struct p1_motion_ring *r,uint64_t now,uint64_t max_age,struct p1_bearing *out)
{
    if (!r || !out || !r->online || r->version!=P1_MOTION_VERSION || !r->rotated[0] || !max_age) return false;
    struct p1_bearing v={0};
    const struct p1_motion_rotation *rotation=&r->rotation[0][(r->rotated[0]-1)%P1_MOTION_DEPTH];
    if (!p1_compass_pose(rotation,&v) || v.time>now || now-v.time>max_age) return false;
    for (unsigned i=0;i<3;i++) {
        const struct p1_motion_sample *choice=NULL;
        unsigned written=r->written[i];
        for (unsigned j=0;j<P1_MOTION_DEPTH && j<written;j++) {
            const struct p1_motion_sample *s=&r->values[i][(written-1-j)%P1_MOTION_DEPTH];
            if (!s->hub || !s->time || s->time>now || now-s->time>max_age || s->hub>v.hub) continue;
            choice=s;break;
        }
        if (!choice) return false;
        const struct p1_motion_cal *c=p1_motion_at(r,i,choice->hub);
        bool corrected=false;
        double *dst=i==0?v.acceleration:i==1?v.rotation:v.field;
        if (!p1_motion_vector(choice,i,c,dst,&corrected) || (i && !corrected)) return false;
        if (i==2) v.calibration=c->quality<v.source?c->quality:v.source;
    }
    p1_compass_compare(&v);
    *out=v;
    return true;
}
#endif
