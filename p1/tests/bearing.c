#include <assert.h>
#include <stdio.h>
#include "p1-bearing.h"
static uint32_t bits(float f){uint32_t x;memcpy(&x,&f,4);return x;}
static void feed(struct p1_motion_ring *r,double yaw,double pitch,double roll) {
    double z=-yaw*.5,x=pitch*.5,y=roll*.5;
    double c=cos(z),s=sin(z),a=cos(x),b=sin(x),m=cos(y),n=sin(y);
    double q[]={c*b*m-s*a*n,c*a*n+s*b*m,c*b*n+s*a*m,c*a*m-s*b*n};
    /* Independent matrix path. Z(-yaw) X(pitch) Y(roll), active rotations. */
    double u[3]={-cos(pitch)*sin(roll),sin(pitch),cos(pitch)*cos(roll)};
    double north[3]={-sin(yaw)*cos(roll)+cos(yaw)*sin(pitch)*sin(roll),
        cos(yaw)*cos(pitch),-sin(yaw)*sin(roll)-cos(yaw)*sin(pitch)*cos(roll)};
    memset(r,0,sizeof(*r));r->online=1;r->version=P1_MOTION_VERSION;
    struct p1_motion_rotation *rotation=&r->rotation[0][0];
    *rotation=(struct p1_motion_rotation){.time=506,.hub=500,.quality=2};
    r->rotated[0]=1;
    for (unsigned i=0;i<4;i++) rotation->xyzw[i]=bits(q[i]);
    for (unsigned i=0;i<3;i++) {
        r->written[i]=2;
        r->values[i][0]=(struct p1_motion_sample){.time=504,.hub=498,.quality=3};
        r->values[i][1]=(struct p1_motion_sample){.time=508,.hub=502,.quality=3};
        if (i) {
            struct p1_motion_cal k={.hub=490,.quality=3,.flags=1,.revision=1};
            r->correction[i-1]=r->history[i-1][0]=k;
        }
        for(unsigned j=0;j<3;j++) {
            r->values[i][0].bits[j]=bits(i==0?u[j]*9.80665:i==1?0:north[j]*26-u[j]*38);
            r->values[i][1].bits[j]=bits(NAN);
        }
    }
}
int main(void) {
    struct p1_motion_ring r;
    struct p1_bearing v;
    unsigned tested=0;
    for (int yaw=0;yaw<360;yaw+=5) for (int pitch=-80;pitch<=80;pitch+=10) for (int roll=-180;roll<=180;roll+=15) {
        feed(&r,yaw/P1_DEGREES,pitch/P1_DEGREES,roll/P1_DEGREES);
        assert(p1_compass_snapshot(&r,510,30,&v) && v.time==506 && v.hub==500);
        assert(v.heading>=0 && v.heading<360 && p1_wrap_distance(v.heading,yaw)<.0001);
        assert(v.independent>=0 && v.separation<.0001 && v.alignment<.0001);
        assert(v.calibration==2 && fabs(p1_norm3(v.g)-1)<1e-6);
        assert(fabs(1-(v.q[0]*v.q[0]+v.q[1]*v.q[1]+v.q[2]*v.q[2]+v.q[3]*v.q[3]))<1e-6);
        for (unsigned i=0;i<3;i++) assert(fabs(v.g[i]-v.acceleration[i])<1e-6);
        tested++;
    }
    feed(&r,1.3,90/P1_DEGREES,0);assert(p1_compass_snapshot(&r,510,30,&v));
    assert(v.heading<0 && v.independent<0 && v.separation<0);
    assert(!p1_compass_snapshot(&r,503,20,&v) && !p1_compass_snapshot(&r,540,30,&v));
    feed(&r,0,0,0);r.history[1][0].quality=0;assert(!p1_compass_snapshot(&r,510,30,&v));
    feed(&r,0,0,0);r.values[1][0].time=1;assert(!p1_compass_snapshot(&r,510,30,&v));
    feed(&r,0,0,0);r.rotation[0][0].xyzw[0]=bits(NAN);assert(!p1_compass_snapshot(&r,510,30,&v));
    feed(&r,0,0,0);r.rotation[0][0].quality=0;assert(!p1_compass_snapshot(&r,510,30,&v));
    feed(&r,0,0,0);r.online=0;assert(!p1_compass_snapshot(&r,510,30,&v));
    assert(p1_wrap_distance(359,1)==2 && p1_wrap_distance(4,355)==9);
    printf("%u rotations, independent field, vertical, stale, reset and invalid tests passed\n",tested);
}
