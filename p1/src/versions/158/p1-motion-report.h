/* Local 20F66 port, Raphael V11 hardware inputs. Follow sns_std_sensor,
 * sns_ambient_light, sns_proximity and sns_cal from the phone's vendor
 * snapshot. No raw trace, coefficients or identifiers go into the log. */
#ifndef P1_MOTION_REPORT_H
#define P1_MOTION_REPORT_H
#include "p1-motion.h"
static bool
p1_ssc_floats(const struct p1_field *f,uint32_t *v,unsigned max,unsigned *used)
{
    if ((f->wire!=5 && f->wire!=2) || (f->bytes.n&3) || *used>max || f->bytes.n/4>max-*used) return false;
    for (unsigned i=0;i<f->bytes.n;i+=4) {
        uint32_t word=p1_s32(f->bytes.p+i);
        if (((word>>23)&255)==255) return false;
        v[(*used)++]=word;
    }
    return true;
}
static bool
p1_ssc_calibration(struct p1_pb b,uint64_t hub,struct p1_motion_cal *cal)
{
    struct p1_motion_cal temp={.hub=hub,.revision=cal->revision+1};
    unsigned count[3]={0};
    bool has_status=false;
    while (b.n) {
        struct p1_field f;
        if (!p1_pb_field(&b,&f)) return false;
        if (f.id<=3) {
            uint32_t *dst=f.id==1?temp.bias:f.id==2?temp.scale:temp.matrix;
            if (!p1_ssc_floats(&f,dst,f.id==3?9:3,count+f.id-1)) return false;
        } else if (f.id==4) {
            if (has_status || f.wire || f.val>3) return false;
            temp.quality=(uint32_t)f.val;has_status=true;
        }
    }
    for (unsigned i=0;i<3;i++) {
        if (!count[i]) continue;
        if (count[i]!=(i==2?9u:3u)) return false;
        temp.flags|=1u<<i;
    }
    if (!has_status || !hub || (cal->revision && cal->hub>hub)) return false;
    *cal=temp;
    return true;
}
/* SNS_STD_SENSOR_MSGID_SNS_STD_SENSOR_PHYSICAL_CONFIG_EVENT. The
 * frequency and DRI fields are optional, a reported zero is meaningful. */
static bool
p1_ssc_config(struct p1_pb b,unsigned *rate,unsigned *dri,unsigned *present)
{
    unsigned seen=0;
    while (b.n) {
        struct p1_field f;
        if (!p1_pb_field(&b,&f)) return false;
        if (f.id==1) {
            int32_t value;
            if ((seen&1) || f.wire!=5 || !p1_ssc_milli((uint32_t)f.val,&value) || value<0) return false;
            *rate=(unsigned)value;seen|=1u;
        } else if (f.id==8) {
            if ((seen&2) || f.wire || f.val>1) return false;
            *dri=(unsigned)f.val;seen|=2u;
        }
    }
    *present=seen;
    if (!(seen&1)) *rate=0;
    if (!(seen&2)) *dri=0;
    return true;
}
static bool
p1_ssc_reading(struct p1_pb b,unsigned type,int32_t xyz[3],uint32_t bits[4],unsigned *quality,unsigned *width)
{
    unsigned count=0;bool status=false;
    *quality=4;*width=0;
    if (type==P1_SSC_ORIENT) {
        bool seen=false;
        while (b.n) {
            struct p1_field f;
            if (!p1_pb_field(&b,&f)) return false;
            if (f.id!=1) continue;
            if (seen || f.wire || (f.val>3 && f.val!=~(uint64_t)0)) return false;
            seen=true;xyz[0]=f.val>3?-1:(int32_t)f.val;
        }
        *width=1;
        return seen; /* enumeration, no accuracy field in sns_device_orient */
    }
    if (type==P1_SSC_PROX) {
        unsigned fields=0;
        while (b.n) {
            struct p1_field f;
            if (!p1_pb_field(&b,&f)) return false;
            if (f.id>3) continue;
            if (f.wire || fields&(1u<<f.id) || f.val>(f.id==1?1u:f.id==2?0xffffffffu:3u)) return false;
            fields|=1u<<f.id;
            if (f.id==3) *quality=(unsigned)f.val;
            else bits[f.id-1]=(uint32_t)f.val;
        }
        if (fields!=14) return false;
        xyz[0]=(int32_t)bits[0];*width=2;
        return true;
    }
    /* The Android ALS contract only assigns meanings to lux and ADC.
     * Permit bounded vendor extensions but never interpret those lanes. */
    uint32_t lanes[16]={0};
    bool rv=type==P1_SSC_GEOMAG || type==P1_SSC_GAME;
    while (b.n) {
        struct p1_field f;
        if (!p1_pb_field(&b,&f)) return false;
        if (f.id==1) {
            if (!p1_ssc_floats(&f,lanes,type==P1_SSC_LIGHT?16u:rv?4u:3u,&count)) return false;
        } else if (f.id==2) {
            if (status || f.wire || f.val>3) return false;
            *quality=(unsigned)f.val;status=true;
        }
    }
    if (type==P1_SSC_LIGHT) {
        if (!count || !p1_ssc_milli(lanes[0],xyz) || xyz[0]<0 || ((lanes[0]>>31) && (lanes[0]<<1))) return false;
        bits[0]=lanes[0];
    } else if (rv) {
        if (count!=4 || !status) return false;
        unsigned norm=0;
        for (unsigned i=0;i<4;i++) {
            int32_t v;
            if (!p1_ssc_milli(lanes[i],&v) || v < -1001 || v>1001) return false;
            if (i<3) xyz[i]=v;
            norm+=(unsigned)(v*v);bits[i]=lanes[i];
        }
        /* No FP in XNU. Rounding four lanes by <=0.0005 perturbs
         * squared norm by <=0.002001. Require a unit quaternion. */
        if (norm<990000 || norm>1010000) return false;
    } else {
        if (type<1 || type>3 || count!=3) return false;
        for (unsigned i=0;i<3;i++) {
            if (!p1_ssc_milli(lanes[i],xyz+i)) return false;
            bits[i]=lanes[i];
        }
    }
    *width=count;
    return true;
}
#endif
