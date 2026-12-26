/* Raphael light policy reads two on-change SSC streams. The active accel
 * stream supplies a liveness timestamp, never accelerometer values. */
#include "p1-light.h"
static int
p1_light_read SYSCTL_HANDLER_ARGS
{
#pragma unused(oidp,arg1,arg2)
    if (req->newptr!=USER_ADDR_NULL || kauth_cred_getuid(kauth_cred_get())!=0) return EPERM;
    char who[32]={0};
    proc_selfname(who,sizeof(who));
    if (strcmp(who,"p1-light")) return EPERM;
    if (!p1_continuous || !p1_motion_enabled || p1_slpi_cancel ||
        os_atomic_load(&p1_service_phase,acquire)!=P1_SERVING) return ENXIO;
    struct p1_light_sample out={0};
    lck_mtx_lock(&p1_ssc_lock);
    if (!p1_ssc.lost && p1_motion.online && p1_motion.written[0] &&
        p1_motion.written[3] && p1_motion.written[4]) {
        const struct p1_motion_sample *a=&p1_motion.values[0][(p1_motion.written[0]-1)%P1_MOTION_DEPTH];
        const struct p1_motion_sample *l=&p1_motion.values[3][(p1_motion.written[3]-1)%P1_MOTION_DEPTH];
        const struct p1_motion_sample *p=&p1_motion.values[4][(p1_motion.written[4]-1)%P1_MOTION_DEPTH];
        out.version=P1_LIGHT_VERSION;out.sequence=p1_motion.written[3];
        out.heartbeat=a->time;out.light_time=l->time;out.proximity_time=p->time;
        out.lux_bits=l->bits[0];out.nearby=p->bits[0];out.light_quality=l->quality;out.proximity_quality=p->quality;
    }
    lck_mtx_unlock(&p1_ssc_lock);
    if (!out.version || p1_slpi_cancel || os_atomic_load(&p1_service_phase,acquire)!=P1_SERVING) return EAGAIN;
    return SYSCTL_OUT(req,&out,sizeof(out));
}
SYSCTL_PROC(_kern,OID_AUTO,p1_light,CTLTYPE_STRUCT|CTLFLAG_RD|CTLFLAG_LOCKED,
    NULL,0,p1_light_read,"S,p1_light_sample","Raphael ambient light and proximity state");
