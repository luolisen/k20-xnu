/* Debounce operates on elapsed time, including unchanged on-change readings.
 * No physical units are inferred from Apple's user-visible slider. */
#ifndef P1_LIGHT_POLICY_H
#define P1_LIGHT_POLICY_H
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include "p1-light-curve.h"
static double p1_curve_eval(double x,const double *xs,const double *ys,unsigned n) {
    if (x<=xs[0]) return ys[0];
    for(unsigned i=1;i<n;i++) if (x<=xs[i])
        return ys[i-1]+(ys[i]-ys[i-1])*((x-xs[i-1])/(xs[i]-xs[i-1]));
    return ys[n-1];
}
static int p1_light_percent(double lux) {
    if (!isfinite(lux) || lux<0) return -1;
    double nits=p1_curve_eval(lux,p1_curve_lux,p1_curve_nits,17);
    double level=p1_curve_eval(nits,p1_curve_panel,p1_curve_backlight,68);
    /* The diagnostic keeps the panel readable at the low end. */
    int n=(int)(level*100.0/255.0+0.5);
    return n<4?4:n>100?100:n;
}
struct p1_light_policy {
    uint64_t since,started,hold,update,last;
    double accepted;
    int dir,target,observed;
    bool running,settled;
};
static inline int p1_light_step(struct p1_light_policy *s,uint64_t now,double lux,int panel,bool ready) {
    int level=p1_light_percent(lux);
    if (!ready || panel<1 || panel>100 || level<0 || now<s->last) {
        s->running=false;s->settled=false;s->dir=0;s->last=now;return 0;
    }
    s->last=now;
    if (!s->running) {
        s->running=true;s->started=now;s->observed=panel;s->target=panel;s->accepted=lux;s->dir=0;
        return 0;
    }
    if (abs(panel-s->observed)>2) {
        /* Manual change: adopt the new level until the environment changes. */
        s->observed=s->target=panel;s->accepted=lux;s->dir=0;s->settled=true;s->hold=now+10000;return 0;
    }
    if (now-s->started<P1_MS_WARM || now<s->hold) return 0;
    unsigned i=0;
    while (i<16 && s->accepted>=p1_curve_lux[i+1]) i++;
    double up=s->accepted*(1.0+p1_curve_up[i]/1000.0),down=s->accepted*(1.0-p1_curve_down[i]/1000.0);
    int dir=!s->settled ? (level>panel?1:-1) : lux>up?1:lux<down?-1:0;
    if (dir!=s->dir) {s->dir=dir;s->since=now;}
    if (dir && now-s->since>=(dir>0?P1_MS_BRIGHT:P1_MS_DARK)) {
        s->target=level;s->accepted=lux;s->dir=0;s->settled=true;
    }
    /* Pause the old ramp as soon as a new target is being evaluated. */
    if (s->dir || now<s->update+500 || abs(panel-s->target)<2) return 0;
    int delta=s->target-panel;
    return panel+(delta>5?5:delta< -5?-5:delta);
}
#endif
