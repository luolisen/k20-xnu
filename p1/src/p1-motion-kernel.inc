/* Called after validation with the SSC lock held. Preserve both clocks.
 * Only committed events (including the final enclosing UID check) publish.
 * Passive accuracy zero, unknown status and missing QMI acknowledgements
 * are counted separately and never advertised as valid hardware readings. */
static struct p1_motion_ring p1_motion;
static void
p1_motion_accept(struct p1_ssc_port *p,unsigned before)
{
    const struct p1_ssc_observation *o=&p->seen;
    if (!p1_motion_enabled || !p->sent || !p->reply || !p->client_reply || p->result || p->error ||
        p->closed || p->stop_sent || !p->type || p->type>=P1_SSC_TYPES) return;
    if (p->type==P1_SSC_GCAL || p->type==P1_SSC_MCAL) {
        if (o->cal.revision) {
            unsigned index=p->type-P1_SSC_GCAL;
            p1_motion.correction[index]=o->cal;
            p1_motion.history[index][(o->cal.revision-1)%P1_MOTION_DEPTH]=o->cal;
        }
        return;
    }
    if (p1_fusion_enabled && (p->type==P1_SSC_GEOMAG || p->type==P1_SSC_GAME)) {
        if (o->samples==before || !o->quality || o->quality>3) return;
        unsigned i=p->type-P1_SSC_GEOMAG;
        struct p1_motion_rotation *r=&p1_motion.rotation[i][p1_motion.rotated[i]%P1_MOTION_DEPTH];
        r->time=mach_absolute_time();r->hub=o->last_ts;r->quality=o->quality;
        memcpy(r->xyzw,o->bits,sizeof(r->xyzw));
        p1_motion.rotated[i]++;
        return;
    }
    if (p->type>P1_MOTION_SOURCES || o->samples==before) return;
    unsigned i=p->type-1;
    p1_motion.batches[i]+=o->samples-before-1;
    if (!o->quality || o->quality>3) return;
    struct p1_motion_sample *slot=&p1_motion.values[i][p1_motion.written[i]%P1_MOTION_DEPTH];
    slot->time=mach_absolute_time();slot->hub=o->last_ts;
    memcpy(slot->bits,o->bits,sizeof(slot->bits));slot->quality=o->quality;
    p1_motion.written[i]++;
    p1_motion.online=1;
    p1_motion.version=P1_MOTION_VERSION;
}
static void
p1_motion_status(unsigned tick)
{
    if (!p1_motion_enabled || (tick!=120 && tick%200)) return;
    uint32_t totals[5],cal[2];
    lck_mtx_lock(&p1_ssc_lock);
    memcpy(totals,p1_motion.written,sizeof(totals));
    for (unsigned i=0;i<2;i++) cal[i]=p1_motion.correction[i].revision;
    lck_mtx_unlock(&p1_ssc_lock);
    tell("P1motion: tick=%u accel=%u gyro=%u mag=%u light=%u prox=%u gcal=%u mcal=%u\n",
        tick,totals[0],totals[1],totals[2],totals[3],totals[4],cal[0],cal[1]);
}
#if defined(P1_SENSOR_INSTANCE) && !defined(P1_MOTION_SIM)
static int
p1_motion_read SYSCTL_HANDLER_ARGS
{
#pragma unused(oidp,arg1,arg2)
    if (!p1_motion_enabled || p1_slpi_cancel) return ENXIO;
    if (req->newptr!=USER_ADDR_NULL) return EPERM;
    char who[32]={0};
    proc_selfname(who,sizeof(who));
    uid_t uid=kauth_cred_getuid(kauth_cred_get());
    bool compass=p1_compass_enabled && uid==501 && !strcmp(who,"Compass");
    bool client=!strcmp(who,"backboardd") || (!p1_store_motion && !strcmp(who,"p1-motion"));
    if (!compass && (!client || (uid!=0 && uid!=501))) return EPERM;
    /* No faulting copyout or allocation while holding the GLINK receiver lock. */
    struct p1_motion_ring *copy=kalloc_data(sizeof(*copy),Z_WAITOK|Z_ZERO);
    if (!copy) return ENOMEM;
    lck_mtx_lock(&p1_ssc_lock);
    memcpy(copy,&p1_motion,sizeof(*copy));
    lck_mtx_unlock(&p1_ssc_lock);
    int rc=copy->version==P1_MOTION_VERSION ? SYSCTL_OUT(req,copy,sizeof(*copy)) : EAGAIN;
    memset(copy,0,sizeof(*copy));kfree_data(copy,sizeof(*copy));
    return rc;
}
SYSCTL_PROC(_kern,OID_AUTO,p1_motion,CTLTYPE_STRUCT|CTLFLAG_RD|CTLFLAG_LOCKED,
    NULL,0,p1_motion_read,"S,p1_motion_ring","Raphael RAM sensor snapshot");
#endif
