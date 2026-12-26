/* A single diagnostic consumer of the validated SSC rings. No new user
 * interface, no additional SSC client, no raw vectors in the loader log.
 * Per-axis first differences reject the constant component of gravity. */
#ifndef P1_ERM_IMU_H
#define P1_ERM_IMU_H
#include "p1-motion.h"
struct p1_erm_window {
    uint64_t sum,peak;
    uint32_t count;
    int32_t peak_us;
};
struct p1_erm_measure {
    struct p1_erm_window win[3];
    uint64_t last_us,last_hub;
    int32_t previous[3];
    uint32_t serial,largest_gap,bad,batches;
};
struct p1_erm_pair {
    uint64_t start;
    struct p1_erm_measure axes[2];
};
static inline void
p1_erm_add(struct p1_erm_measure *m,uint64_t origin,uint32_t serial,uint64_t us,
    uint64_t hub,unsigned quality,const int32_t v[3])
{
    if (serial<=m->serial) return;
    bool fresh=us && hub && quality>=1 && quality<=3;
    bool prior=m->serial!=0;
    if (prior && (m->serial+1!=serial || us<=m->last_us || hub<=m->last_hub)) fresh=false;
    uint64_t delta=us-m->last_us;
    if (prior && delta>m->largest_gap) m->largest_gap=delta>0xffffffffu?0xffffffffu:(uint32_t)delta;
    uint64_t power=0;
    for (unsigned j=0;j<3;j++) {
        /* Vectors have already passed p1_ssc_milli. Reject bad scale or
         * saturation before doing arithmetic on any component. */
        if (v[j]<-250000 || v[j]>250000) {m->bad++;return;}
        int64_t diff=(int64_t)v[j]-m->previous[j];
        power+=(uint64_t)(diff*diff);
        m->previous[j]=v[j];
    }
    m->serial=serial;m->last_us=us;m->last_hub=hub;
    if (!fresh) {m->bad++;return;}
    if (!prior || us+400000<origin || us>origin+500000) return;
    int32_t t=(int32_t)((int64_t)us-(int64_t)origin);
    unsigned k=t<=-30000?0:t>=0 && t<160000?1:t>=270000?2:3;
    if (k==3) return;
    struct p1_erm_window *w=m->win+k;
    w->sum+=power;w->count++;
    if (power>w->peak) {w->peak=power;w->peak_us=t;}
}
#ifdef KERNEL
bool p1_erm_observe(struct p1_erm_pair *pair);
#endif
#endif
