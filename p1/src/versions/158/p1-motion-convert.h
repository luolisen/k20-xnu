/* Only the SDSP calibration streams carry corrections to apply here.
 * The physical streams are already in the handset frame with the factory
 * adjustment applied, as per Raphael's sns_{gyro,accel,mag}.proto. */
#ifndef P1_MOTION_CONVERT_H
#define P1_MOTION_CONVERT_H
#include <stdbool.h>
#include <stdint.h>
#include <math.h>
#include <string.h>
#include "p1-motion.h"
static double
p1_motion_float(uint32_t word)
{
    float value;
    memcpy(&value,&word,sizeof(value));
    return value;
}
static bool
p1_motion_vector(const struct p1_motion_sample *p,unsigned type,const struct p1_motion_cal *cal,
                 double v[3],bool *corrected)
{
    if (!p || !p->time || !p->hub || !p->quality || p->quality>3 || type>=3 || !v || !corrected) return false;
    *corrected=false;
    double raw[3];
    for (unsigned j=0;j<3;j++) {
        raw[j]=p1_motion_float(p->bits[j]);
        if (!isfinite(raw[j])) return false;
    }
    bool apply=type && cal && cal->revision && cal->hub && cal->hub<=p->hub && cal->flags &&
               cal->quality && cal->quality<=3 && !(cal->flags&~7u);
    if (apply) {
        for (unsigned j=0;j<3;j++) {
            if (cal->flags&2) raw[j]*=p1_motion_float(cal->scale[j]);
            if (cal->flags&1) raw[j]-=p1_motion_float(cal->bias[j]);
        }
        *corrected=true;
    }
    for (unsigned j=0;j<3;j++) {
        double val=raw[j];
        if (apply && (cal->flags&4)) {
            val=0;
            for (unsigned k=0;k<3;k++) val+=p1_motion_float(cal->matrix[j*3+k])*raw[k];
        }
        if (!type) val=-val/9.80665;
        if (!isfinite(val) || fabs(val)>32767.0) return false; /* 16.16 HID values */
        v[j]=val;
    }
    return true;
}
static inline uint32_t
p1_motion_begin(uint32_t written,uint32_t seen,uint32_t *dropped)
{
    const uint32_t available=written-seen;
    if (available<=P1_MOTION_DEPTH) return seen;
    *dropped+=available-P1_MOTION_DEPTH;
    return written-P1_MOTION_DEPTH;
}
#endif
