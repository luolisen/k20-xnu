/* The QRTR callback holds qrtr_calling. Copy a fixed record under a
 * separate lock and never hold either mutex during SYSCTL_OUT. */
#include "p1-gnss.h"
static LCK_MTX_DECLARE(p1_gnss_lock,&wifi_lock_group);
static struct p1_gnss_sample p1_gnss_visible;
static uint32_t p1_gnss_seen,p1_gnss_sent,p1_gnss_rejected;
static void p1_gnss_revoke(void) {
    lck_mtx_lock(&p1_gnss_lock);
    memset(&p1_gnss_visible,0,sizeof(p1_gnss_visible));
    lck_mtx_unlock(&p1_gnss_lock);
}
static void p1_gnss_publish(const struct p1_loc_event *e,bool valid) {
    if (!p1_loc.orbit_enabled || p1_loc.closing || !p1_loc.active || p1_loc.phase!=LOC_TRACK ||
        !p1_loc.started || p1_loc.engine!=1 || raphael_modem_mode!=1) return;
    /* No startup placeholder, stale successful fix, or in-progress position
     * is ever presented as fresh. Status and reception survive a no-fix epoch. */
    struct p1_gnss_sample s={0};
    s.version=P1_GNSS_VERSION;s.sequence=++p1_gnss_seen;
    s.engine=p1_loc.engine;s.reports=p1_loc.reports;s.lists=p1_loc.lists;
    s.status=e->status;s.tech=e->tech;s.used=e->used;s.fixes=p1_loc.fixes;
    s.visible=p1_loc.last_view;s.tracking=p1_loc.last_track;
    s.signal=p1_loc.last_signal;s.search=p1_loc.last_search;
    s.observations=p1_loc.meas_sv;s.fresh=p1_loc.meas_fresh;
    s.peak10=p1_loc.meas_best;s.systems=p1_loc.meas_systems;
    s.received_us=now_us();
    if (valid) {
        clock_sec_t seconds=0;clock_usec_t us=0;
        clock_get_calendar_microtime(&seconds,&us);
        s.valid=1;s.lat_bits=e->lat;s.lon_bits=e->lon;s.accuracy=e->accuracy;s.utc_ms=e->utc;
        if (!p1_gnss_position(&s,(uint64_t)seconds*1000+us/1000)) {
            p1_gnss_rejected++;p1_gnss_clear_fix(&s);
        } else p1_gnss_sent++;
    }
    s.clock_rejects=p1_gnss_rejected;
    lck_mtx_lock(&p1_gnss_lock);
    p1_gnss_visible=s;
    lck_mtx_unlock(&p1_gnss_lock);
}
static int p1_gnss_read SYSCTL_HANDLER_ARGS {
#pragma unused(oidp,arg1,arg2)
    if (req->newptr!=USER_ADDR_NULL || kauth_cred_getuid(kauth_cred_get())!=0) return EPERM;
    char name[32]={0};
    proc_selfname(name,sizeof(name));
    if (strcmp(name,"p1-gnss")) return EPERM;
    struct p1_gnss_sample copy;
    lck_mtx_lock(&p1_gnss_lock);copy=p1_gnss_visible;lck_mtx_unlock(&p1_gnss_lock);
    if (!p1_gnss_live(&copy,now_us())) return EAGAIN;
    return SYSCTL_OUT(req,&copy,sizeof(copy));
}
SYSCTL_PROC(_kern,OID_AUTO,p1_gnss,CTLTYPE_STRUCT|CTLFLAG_RD|CTLFLAG_LOCKED,
    NULL,0,p1_gnss_read,"S,p1_gnss_sample","Raphael private RAM GNSS receiver");
