/* Sensor translation unit only. Copy briefly under the receiver lock.
 * Never wait for haptic hardware or write a log while holding it. */
#include "p1-erm-imu.h"
bool
p1_erm_observe(struct p1_erm_pair *pair)
{
    if (os_atomic_load(&p1_service_phase,acquire)!=P1_SERVING ||
        !p1_continuous || p1_store_motion || !p1_motion_enabled || p1_slpi_cancel) return false;
    static struct p1_motion_sample snapshot[2][P1_MOTION_DEPTH]; /* one diagnostic worker */
    uint32_t count[2],batches[2];
    lck_mtx_lock(&p1_ssc_lock);
    bool ready=!p1_ssc.lost && p1_motion.online && p1_motion.written[0]>=3000 && p1_motion.written[1]>=3000;
    if (ready) {
        memcpy(count,p1_motion.written,sizeof(count));
        memcpy(batches,p1_motion.batches,sizeof(batches));
        memcpy(snapshot,p1_motion.values,sizeof(snapshot));
    }
    lck_mtx_unlock(&p1_ssc_lock);
    if (!ready) return false;
    for (unsigned i=0;i<2;i++) {
        const struct p1_motion_sample *last=&snapshot[i][(count[i]-1)%P1_MOTION_DEPTH];
        uint64_t now=mach_absolute_time(),ns=0;
        if (!last->time || last->time>now) return false;
        absolutetime_to_nanoseconds(now-last->time,&ns);
        if (ns>80000000ull) return false;
        if (!pair) continue;
        struct p1_erm_measure *m=pair->axes+i;
        if (!m->serial) m->batches=batches[i];
        if (m->batches!=batches[i]) m->bad++;
        for (unsigned j=count[i]-P1_MOTION_DEPTH;j<count[i];j++) {
            const struct p1_motion_sample *s=&snapshot[i][j%P1_MOTION_DEPTH];
            if (j+1<=m->serial) continue;
            int32_t v[3];
            if (!p1_ssc_milli(s->bits[0],v) || !p1_ssc_milli(s->bits[1],v+1) ||
                !p1_ssc_milli(s->bits[2],v+2)) return false;
            absolutetime_to_nanoseconds(s->time,&ns);
            p1_erm_add(m,pair->start,j+1,ns/1000,s->hub,s->quality,v);
        }
    }
    return !p1_slpi_cancel && os_atomic_load(&p1_service_phase,acquire)==P1_SERVING;
}
