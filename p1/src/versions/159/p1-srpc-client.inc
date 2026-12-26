/* Runs on the SLPI owner, after the independent GLINK worker has started.
 * The worker only accepts the matching completion, with no DMA access. */
#include "p1-srpc-wire.h"
extern lck_mtx_t hakios_smmu_lock;
static LCK_MTX_DECLARE(p1_rpc_lock,&adsp_lock_group);
static void
p1_sd_sync(vm_offset_t base,unsigned size)
{
    for (vm_offset_t line=base;line<base+size;line+=64)
        __asm__ volatile("dc civac, %0"::"r"(line):"memory");
    __asm__ volatile("dsb sy":::"memory");
}
#include "p1-srpc-dma.inc"
static struct p1_rpc_mailbox p1_rpc_box;
static void p1_sreg_free(void);
static struct {
    unsigned calls,sent,steps,failed,ms,intents,wire_error;
    unsigned handle,method,inputs,outputs,bytes;
    bool open,requested;
    int32_t last;
} p1_rpc;
static void
p1_rpc_input(const uint8_t *data,uint32_t length)
{
    if (!p1_rpc_enabled) return;
    lck_mtx_lock(&p1_rpc_lock);
    p1_rpc_deliver(&p1_rpc_box,data,length);
    lck_mtx_unlock(&p1_rpc_lock);
}
static bool
p1_rpc_prepare(void)
{
    p1_sd.base=ml_io_map_unmappable(P1_SRPC_SMMU,P1_SRPC_SPAN,VM_WIMG_IO);
    if (!p1_sd.base) return false;
    p1_sd.mapped=true;
    vm_offset_t mem=0;
    if (kmem_alloc(kernel_map,&mem,P1_SD_TABLES+P1_SRPC_BYTES,
        KMA_KOBJECT|KMA_ZERO|KMA_DATA,VM_KERN_MEMORY_IOKIT)!=KERN_SUCCESS) return false;
    p1_sd.tables=mem;p1_sd.data=mem+P1_SD_TABLES;
    if (!p1_sd_tables() || p1_slpi_cancel) return false;
    lck_mtx_lock(&hakios_smmu_lock);
    bool ok=p1_sd_publish();
#ifdef P1_SENSOR_INSTANCE
    if (p1_paired) {
        bool audio=p1_pair_ready && p1_dsp_audio_route(p1_audio_match,p1_audio_context,
            p1_sd_read(P1_SD_SMR(p1_audio_match)),p1_sd_read(P1_SD_S2CR(p1_audio_match)));
        tell("P1pair: mapped=%u sensor_slot=%u sensor_cb=%u audio_live=%u\n",
             (unsigned)ok,p1_sd.index,p1_sd.context,(unsigned)audio);
        ok=ok && audio;
    }
#endif
    lck_mtx_unlock(&hakios_smmu_lock);
    return ok;
}
static bool
p1_rpc_finish(bool down)
{
    if (!p1_rpc_enabled) return true;
    /* Never sleep or return the packet to VM from the panic path. */
    if (leaving || !down) return false;
    p1_sreg_free();
    lck_mtx_lock(&hakios_smmu_lock);
    bool ok=p1_sd_restore();
#ifdef P1_SENSOR_INSTANCE
    if (p1_paired && p1_sd.mapped) {
        bool audio=p1_pair_ready && p1_dsp_audio_route(p1_audio_match,p1_audio_context,
            p1_sd_read(P1_SD_SMR(p1_audio_match)),p1_sd_read(P1_SD_S2CR(p1_audio_match)));
        tell("P1pair: restored=%u audio_live=%u\n",(unsigned)ok,(unsigned)audio);
    }
#endif
    lck_mtx_unlock(&hakios_smmu_lock);
    p1_sd.retained=!ok;p1_sd.restored=ok;
    if (ok && p1_sd.tables) {
        p1_sd_sync(p1_sd.data,P1_SRPC_BYTES);
        memset((void *)p1_sd.tables,0,P1_SD_TABLES+P1_SRPC_BYTES);
        kmem_free(kernel_map,p1_sd.tables,P1_SD_TABLES+P1_SRPC_BYTES);
        p1_sd.tables=p1_sd.data=0;
    }
    if (ok && p1_sd.mapped) {
        ml_io_unmap(p1_sd.base,P1_SRPC_SPAN);
        p1_sd.mapped=false;p1_sd.base=0;
    }
    tell("P1sdma: stage=%u on=%u index=%u context=%u sid=%u bytes=%u conflict=%u changed=%u restore=%u retained=%u\n",
        p1_sd.where,(unsigned)p1_sd.enabled,p1_sd.index,p1_sd.context,P1_SRPC_SID,P1_SRPC_BYTES,
        (unsigned)p1_sd.conflict,p1_sd.changed,(unsigned)p1_sd.restored,(unsigned)p1_sd.retained);
    tell("P1sdma: fsr=%u before=%u after=%u syndrome=%u\n",p1_sd.fsr,p1_sd.before,p1_sd.after,p1_sd.syndrome);
    tell("P1sdma: route=%u quirk=%u flush=%u exact=%u retired=%u fault=%u\n",
        (unsigned)p1_sd.route_ok,(unsigned)p1_sd.quirk,(unsigned)p1_sd.tlb_ok,(unsigned)(ok && !p1_sd.retired),
        (unsigned)p1_sd.retired,p1_sd.fsr&P1_SD_FSR);
    return ok;
}
static bool
p1_rpc_available(void)
{
    lck_mtx_lock(&glink_lock);
    struct glink_channel *c=glink.channel+CHANNEL_SRPC;
    p1_rpc.intents=c->our_intent_count;
    bool ready=glink.up && !glink.broken && c->open && c->theirs &&
        c->acknowledged && c->asked && p1_rpc.intents==P1_SRPC_INTENTS;
    lck_mtx_unlock(&glink_lock);
    return ready;
}
static bool
p1_rpc_call(uint32_t handle,uint32_t sc,const struct p1_rpc_arg *args,bool attach)
{
    struct p1_rpc_plan q;
    lck_mtx_lock(&p1_rpc_lock);
    bool idle=!p1_rpc_box.quarantined && !p1_rpc_box.tag && !p1_rpc_box.complete;
    lck_mtx_unlock(&p1_rpc_lock);
    if (!idle || !p1_sd.enabled || p1_slpi_cancel || !p1_rpc_available() ||
        !p1_rpc_encode(&q,(uint8_t *)p1_sd.data,++p1_rpc.calls,handle,sc,args,attach)) return false;
    p1_sd_sync(p1_sd.data,q.span);
    lck_mtx_lock(&p1_rpc_lock);
    bool armed=p1_rpc_arm(&p1_rpc_box,q.tag);
    lck_mtx_unlock(&p1_rpc_lock);
    if (!armed) return false;
    uint64_t began=now_us();
    int rc=glink_send(glink.channel+CHANNEL_SRPC,q.message,sizeof(q.message));
    bool reply=false;
    int32_t status=-1;
    if (!rc) p1_rpc.sent++;
    else p1_rpc.wire_error=(unsigned)rc;
    for (unsigned i=0;!rc && i<5000 && !p1_slpi_cancel;i++) {
        lck_mtx_lock(&p1_rpc_lock);
        reply=p1_rpc_consume(&p1_rpc_box,&status);
        bool dead=p1_rpc_box.quarantined;
        lck_mtx_unlock(&p1_rpc_lock);
        if (reply || dead || now_us()-began>=5000000 || !p1_rpc_available()) break;
        sleep_ms(1);
    }
    p1_rpc.ms=(unsigned)((now_us()-began)/1000);
    if (!reply) {
        lck_mtx_lock(&p1_rpc_lock);
        p1_rpc_box.quarantined=true;
        lck_mtx_unlock(&p1_rpc_lock);
        p1_rpc.failed++;return false;
    }
    p1_rpc.last=status;
    if (status) {p1_rpc.failed++;return false;}
    p1_sd_sync(p1_sd.data,q.span);
    return p1_rpc_result(&q,(const uint8_t *)p1_sd.data,args);
}
#include "p1-sfile-service.inc"
static void
p1_rpc_start(void)
{
    if (!p1_rpc_enabled || p1_slpi_cancel) return;
    p1_rpc.last=-1;
    for (unsigned i=0;i<2000 && !p1_slpi_cancel && !p1_rpc_available();i++) sleep_ms(1);
    p1_rpc.open=p1_rpc_available();
    if (!p1_rpc.open || p1_slpi_cancel || !p1_sreg_load() || !p1_rpc_prepare()) return;
    uint32_t client=P1_RPC_PID;
    const struct p1_rpc_arg id={&client,sizeof(client)};
    if (!p1_rpc_call(1,P1_RPC_SC(0,1,0),&id,true)) return;
    p1_rpc.steps=1;
    char name[]="adsp_default_listener";
    uint8_t error[256]={0};
    uint32_t lengths[]={sizeof(name),sizeof(error)},result[2]={0};
    const struct p1_rpc_arg open[]={{lengths,sizeof(lengths)},{name,sizeof(name)},
        {result,sizeof(result)},{error,sizeof(error)}};
    if (!p1_rpc_call(0,P1_RPC_SC(0,2,2),open,false) || !result[0] || result[1]) return;
    p1_rpc.steps=2;
    if (!p1_rpc_call(result[0],0,NULL,false)) return;
    p1_rpc.steps=3;
    if (!p1_rpc_call(3,P1_RPC_SC(3,0,0),NULL,false)) return;
    p1_rpc.steps=4;
    /* The first reverse request is classified without logging its payload.
     * Only mode 5 may serve the prevalidated registry. */
    uint32_t prim[4]={0,0xffffffffu,0,256},back[4]={0};
    uint8_t request[256]={0};
    const struct p1_rpc_arg next[]={{prim,sizeof(prim)},{NULL,0},{back,sizeof(back)},{request,sizeof(request)}};
    if (!p1_rpc_call(3,P1_RPC_SC(4,2,2),next,false) || back[3]>sizeof(request)) return;
    p1_rpc.steps=5;
    p1_rpc.requested=true;p1_rpc.handle=back[1];p1_rpc.method=(back[2]>>24)&31;
    p1_rpc.inputs=(back[2]>>16)&255;p1_rpc.outputs=(back[2]>>8)&255;p1_rpc.bytes=back[3];
    if (p1_files_enabled) p1_sf_begin(back,request);
}
static void
p1_rpc_summary(void)
{
    if (!p1_rpc_enabled) return;
    if (p1_files_enabled) p1_sreg_summary();
    tell("P1frpc: open=%u intents=%u steps=%u calls=%u sent=%u failed=%u wire=%u last=%d ms=%u\n",
        (unsigned)p1_rpc.open,p1_rpc.intents,p1_rpc.steps,p1_rpc.calls,p1_rpc.sent,p1_rpc.failed,
        p1_rpc.wire_error,p1_rpc.last,p1_rpc.ms);
    tell("P1frpc: replies=%u bad=%u foreign=%u late=%u notify=%u isolated=%u\n",
        p1_rpc_box.accepted,p1_rpc_box.bad,p1_rpc_box.foreign,p1_rpc_box.late,p1_rpc_box.notifications,
        (unsigned)p1_rpc_box.quarantined);
    tell("P1frpc: request=%u handle=%u method=%u in=%u out=%u bytes=%u\n",
        (unsigned)p1_rpc.requested,p1_rpc.handle,p1_rpc.method,p1_rpc.inputs,p1_rpc.outputs,p1_rpc.bytes);
}
