/* Runs only from the SLPI owner. One submitted next2 at a time. GLINK
 * reception only posts completions. An idle next2 is normal and is joined
 * by shutting down the signed DSP before releasing its private mapping. */
#include "p1-sfile.h"
static struct p1_service {
    struct p1_sfiles fs;
    struct p1_rpc_plan plan;
    struct p1_rpc_arg args[4];
    uint32_t prim[4],back[4];
    uint8_t bytes[256];
    bool active,pending,stopped,ready,hw;
} *p1_service;
static bool
p1_sreg_identity(struct p1_registry *r)
{
    /* Global SMEM item 137 socinfo_v0_6 and later. Restrict reads to six
     * non-unique hardware descriptors. Check the partition again at end. */
    uint32_t line=0,span=0,where=0;
    uint32_t root=smem_partition(SMEM_GLOBAL,SMEM_GLOBAL,&line,&span);
    struct smem_partition h,end;
    if (!root || span<sizeof(h) || root>SMEM_SIZE-4096 || span>SMEM_SIZE-4096-root ||
        !smem_peek(root,&h,sizeof(h)) || h.host0!=SMEM_GLOBAL || h.host1!=SMEM_GLOBAL ||
        h.size!=span || h.free_uncached<sizeof(h) || h.free_cached>span || h.free_uncached>h.free_cached) return false;
    uint32_t pos=sizeof(h);
    while (pos<h.free_uncached) {
        struct smem_entry e;
        unsigned n=h.free_uncached-pos;
        if (n<sizeof(e) || !smem_peek(root+pos,&e,sizeof(e)) || e.canary!=SMEM_CANARY ||
            e.padding_header>n-sizeof(e) || e.size>n-sizeof(e)-e.padding_header || e.padding_data>e.size) return false;
        if (e.item==137) {
            if (where || e.size-e.padding_data<68) return false;
            where=root+pos+(uint32_t)sizeof(e)+e.padding_header;
        }
        pos+=(uint32_t)sizeof(e)+e.padding_header+e.size;
    }
    if (!where) return false;
    static const unsigned fields[]={0,4,8,52,56,64};
    uint32_t values[6]={0},again[6]={0};
    for (unsigned j=0;j<6;j++) if (!smem_peek(where+fields[j],&values[j],4)) return false;
    for (unsigned j=0;j<6;j++) if (!smem_peek(where+fields[j],&again[j],4)) return false;
    return smem_peek(root,&end,sizeof(end)) && !memcmp(&h,&end,sizeof(h)) &&
        !memcmp(values,again,sizeof(values)) && p1_reg_soc(r,values);
}
static bool
p1_sreg_load(void)
{
    if (!p1_files_enabled) return true;
    uint64_t size=0;int disk=-1;
    const uint8_t *raw=hakios_image_file("fw","raphael-registry.bin",&size,&disk);
    p1_service=kalloc_data(sizeof(*p1_service),Z_WAITOK|Z_ZERO);
    struct p1_service *s=p1_service;
    if (!s) return false;
    struct p1_registry *r=&s->fs.reg;
    s->ready=disk==1 && p1_reg_parse(r,raw,size);
    if (s->ready) {
        lck_mtx_lock(&hakios_smem_alloc_lock);
        s->hw=p1_sreg_identity(r);
        lck_mtx_unlock(&hakios_smem_alloc_lock);
    }
    tell("P1sreg: ready=%u disk=%d size=%llu count=%u hw=%u format=%u soc=%u revision=%u board=%u version=%u subtype=%u\n",
        (unsigned)s->ready,disk,size,r->count,(unsigned)s->hw,r->format,r->id,r->revision,r->platform,r->version,r->subtype);
    return s->ready && s->hw;
}
static bool
p1_sf_post(struct p1_service *s,const uint32_t back[4],const uint8_t *raw)
{
    if (s->stopped || s->pending || p1_slpi_cancel || back[3]>256 || s->fs.requests>=P1_SF_LIMIT ||
        !p1_sd.enabled || !p1_rpc_available()) return false;
    lck_mtx_lock(&p1_rpc_lock);
    bool idle=!p1_rpc_box.tag && !p1_rpc_box.complete && !p1_rpc_box.quarantined;
    lck_mtx_unlock(&p1_rpc_lock);
    if (!idle) return false;
    int32_t result=p1_sf_serve(&s->fs,back[1],back[2],raw,back[3]);
    s->prim[0]=back[0];s->prim[1]=(uint32_t)result;s->prim[2]=s->fs.length;s->prim[3]=sizeof(s->bytes);
    memset(s->back,0,sizeof(s->back));memset(s->bytes,0,sizeof(s->bytes));
    s->args[0]=(struct p1_rpc_arg){s->prim,sizeof(s->prim)};
    s->args[1]=(struct p1_rpc_arg){s->fs.reply,s->fs.length};
    s->args[2]=(struct p1_rpc_arg){s->back,sizeof(s->back)};
    s->args[3]=(struct p1_rpc_arg){s->bytes,sizeof(s->bytes)};
    if (!p1_rpc_encode(&s->plan,(uint8_t *)p1_sd.data,++p1_rpc.calls,3,P1_RPC_SC(4,2,2),s->args,false)) return false;
    p1_sd_sync(p1_sd.data,s->plan.span);
    lck_mtx_lock(&p1_rpc_lock);
    bool armed=p1_rpc_arm(&p1_rpc_box,s->plan.tag);
    lck_mtx_unlock(&p1_rpc_lock);
    if (!armed) return false;
    int rc=glink_send(glink.channel+CHANNEL_SRPC,s->plan.message,sizeof(s->plan.message));
    if (rc) {
        p1_rpc.wire_error=(unsigned)rc;p1_rpc.failed++;
        lck_mtx_lock(&p1_rpc_lock);p1_rpc_box.quarantined=true;lck_mtx_unlock(&p1_rpc_lock);
        return false;
    }
    p1_rpc.sent++;s->pending=true;return true;
}
static void
p1_sf_begin(const uint32_t back[4],const uint8_t *raw)
{
    if (!p1_service || !p1_service->ready || !p1_service->hw) return;
    p1_service->active=true;
    if (!p1_sf_post(p1_service,back,raw)) p1_service->stopped=true;
}
static void
p1_sf_pump(void)
{
    struct p1_service *s=p1_service;
    if (!s || s->stopped || !s->pending || p1_slpi_cancel) return;
    int32_t status=-1;
    lck_mtx_lock(&p1_rpc_lock);
    bool completed=p1_rpc_consume(&p1_rpc_box,&status);
    bool blocked=p1_rpc_box.quarantined;
    lck_mtx_unlock(&p1_rpc_lock);
    if (blocked) {s->stopped=true;return;}
    if (!completed) return;
    s->pending=false;p1_rpc.last=status;
    if (status) {p1_rpc.failed++;s->stopped=true;return;}
    p1_sd_sync(p1_sd.data,s->plan.span);
    if (!p1_rpc_result(&s->plan,(const uint8_t *)p1_sd.data,s->args) ||
        !p1_sf_post(s,s->back,s->bytes)) s->stopped=true;
}
static void
p1_sf_interval(void)
{
    if (!p1_files_enabled || !p1_service || !p1_service->active || p1_service->stopped) {sleep_ms(100);return;}
    uint64_t start=now_us();
    for (unsigned i=0;i<110 && !p1_slpi_cancel && now_us()-start<100000;i++) {
        p1_sf_pump();
        sleep_ms(1);
    }
}
static void
p1_sreg_summary(void)
{
    struct p1_service *s=p1_service;
    if (!s) return;
    const struct p1_sfiles *f=&s->fs;
    tell("P1sfile: requests=%u ok=%u malformed=%u unsupported=%u failed=%u active=%u stopped=%u pending=%u interfaces=%u ctl=%u\n",
        f->requests,f->success,f->malformed,f->unsupported,f->failed,(unsigned)s->active,(unsigned)s->stopped,
        (unsigned)s->pending,f->interface,f->control_ops);
    tell("P1sfile: files=%u closed=%u reads=%u bytes=%u dirs=%u ends=%u entries=%u stats=%u seeks=%u seek_errors=%u\n",
        f->files,f->closed,f->reads,f->read_bytes,f->dirs,f->dir_closed,f->entries,f->stats,f->seeks,f->seek_errors);
    tell("P1sfile: calibration=%u config=%u info=%u control=%u platform=%u denied=%u missing=%u unknown=%u\n",
        f->accessed[1],f->accessed[2],f->accessed[3],f->accessed[4],f->accessed[5],f->denied,f->missing,f->unknown_name);
    tell("P1sfile: first_error=%d handle=%u method=%u in=%u out=%u bytes=%u\n",
        (int32_t)f->first_error,f->first_handle,f->first_method,f->first_nin,f->first_nout,f->first_size);
    if (p1_motion_enabled) tell("P1sdeny: nonread=%u outside=%u calibration=%u config=%u info=%u control=%u platform=%u open=%u dir=%u stat=%u\n",
        f->denied_write,f->write_group[0],f->write_group[1],f->write_group[2],f->write_group[3],
        f->write_group[4],f->write_group[5],f->read_denied[0],f->read_denied[1],f->read_denied[2]);
    for (unsigned i=0;i<32;i++) if (f->methods[i]) tell("P1sfile: method=%u count=%u\n",i,f->methods[i]);
}
static void
p1_sreg_free(void)
{
    if (p1_service) {
        memset(p1_service,0,sizeof(*p1_service));
        kfree_data(p1_service,sizeof(*p1_service));p1_service=NULL;
    }
}
