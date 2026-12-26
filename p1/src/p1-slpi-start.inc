/* This transport instance has one sensor peer. The audio instance owns
 * its own GLINK queues, worker and PAS session. */
#include "p1-slpi-memory.h"
extern bool hakios_raphael_slpi_proxy(bool);
static uint32_t p1_slpi_partition;
static bool p1_slpi_signalled,p1_slpi_power;
static uint32_t
p1_slpi_lookup(uint32_t id,uint32_t *size)
{
    static const uint32_t item[5]={P1_SLPI_IN,P1_SLPI_OUT,478,479,480};
    struct p1_slpi_view d={0};
    *size=0;
    if (!p1_slpi_partition || !p1_slpi_directory(&d) || d.start!=p1_slpi_partition ||
        d.bytes!=196608 || d.line!=32) return 0;
    for (unsigned i=0;i<5;i++) if (id==item[i] && d.found[i]) {
        uint32_t n=d.found[i],a=d.addr[i];
        if ((a&3) || a<d.start+sizeof(struct smem_partition) || a>d.start+d.bytes ||
            n>d.start+d.bytes-a || (i<2 && n!=sizeof(struct smp2p)) ||
            (i==2 && n!=32) || (i==3 && n!=16384) ||
            (i==4 && (n<1024 || (n&7)))) return 0;
        *size=n;
        return a;
    }
    return 0;
}
static bool
p1_slpi_pas(uint64_t operation,uint64_t arguments,uint64_t b,uint64_t c)
{
    uint64_t answer=~0ull;
    int32_t rc=scm("SLPI",operation,arguments,P1_SLPI_PAS,b,c,&answer);
    tell("P1sensor: pas=%u rc=%d answer=%lld\n",(unsigned)operation,rc,(long long)answer);
    return !rc && !answer;
}
static bool
p1_slpi_load(const uint8_t *blob,const struct p1_slpi_image *plan)
{
    vm_offset_t page=0;
    vm_size_t span=(P1_SLPI_MDT+PAGE_MASK)&~(vm_size_t)PAGE_MASK;
    if (!p1_slpi_bounds(plan,P1_SLPI_LENGTH,P1_SLPI_BYTES) || !span ||
        kmem_alloc_contig(kernel_map,&page,span,PAGE_MASK,0,0,KMA_KOBJECT|KMA_ZERO|KMA_DATA,
                          VM_KERN_MEMORY_IOKIT)!=KERN_SUCCESS) return false;
    uint64_t physical=kvtophys(page);
    bool valid=physical && !(physical&PAGE_MASK);
    for (vm_offset_t off=0;valid && off<span;off+=PAGE_SIZE)
        valid=kvtophys(page+off)==physical+off;
    if (valid) {
        memcpy((void *)page,blob,P1_SLPI_MDT);
        for (vm_offset_t line=page;line<page+span;line+=64)
            __asm__ volatile("dc civac, %0"::"r"(line):"memory");
        settle();
        valid=p1_slpi_pas(SCM_PAS_INIT_IMAGE,SCM_VALUE_AND_BUFFER,physical,0);
    }
    kmem_free(kernel_map,page,span);
    if (!valid) return false;
    if (!p1_slpi_pas(SCM_PAS_MEM_SETUP,SCM_THREE_VALUES,P1_SLPI_BASE,P1_SLPI_LENGTH)) return false;
    volatile uint8_t *base=(volatile uint8_t *)ml_io_map_unmappable(P1_SLPI_BASE,P1_SLPI_LENGTH,VM_WIMG_WCOMB);
    if (!base) return false;
    bool wrote=p1_slpi_memory(base,P1_SLPI_LENGTH,blob,P1_SLPI_BYTES,plan,false);
    settle();
    bool ok=wrote && p1_slpi_memory(base,P1_SLPI_LENGTH,blob,P1_SLPI_BYTES,plan,true);
    settle();
    ml_io_unmap((vm_offset_t)base,P1_SLPI_LENGTH);
    tell("P1sensor: memory=%u verify=%u file=%u zero=%u\n",(unsigned)wrote,(unsigned)ok,
         plan->payload,plan->zero_bytes);
    return ok;
}
static bool
p1_slpi_shutdown(void)
{
    /* PAS_SHUTDOWN applies to an authenticated, started core. A rejected
     * header/layout, a cancelled load or failed authentication has no live
     * processor to stop. Match the signed PAS lifetime in the board port. */
    bool live=dsp_started,ack=false,down=!live;
    if (!leaving && (glink.up || link_runs)) link_stop();
    if (live) ack=dsp_ask_to_stop(leaving?50:5000);
    if (live) {
        down=p1_slpi_pas(SCM_PAS_SHUTDOWN,SCM_ONE_VALUE,0,0);
        if (down) dsp_started=false;
    }
    bool dma=p1_rpc_finish(down && !link_runs);
    if (down && p1_slpi_signalled &&
        mailbox_send("{class: image, res: load_state, name: slpi, val: off}")) p1_slpi_signalled=false;
    if (down && !p1_slpi_signalled && p1_slpi_power && !leaving &&
        hakios_raphael_slpi_proxy(false)) p1_slpi_power=false;
    tell("P1sensor: stop live=%u ack=%u down=%u aop_off=%u rails_off=%u thread_off=%u\n",
        (unsigned)live,(unsigned)ack,(unsigned)down,(unsigned)!p1_slpi_signalled,
        (unsigned)!p1_slpi_power,(unsigned)!link_runs);
    return dma && down && !p1_slpi_signalled && !p1_slpi_power && !link_runs;
}
static void
p1_slpi_run(const uint8_t *blob,const struct p1_slpi_image *plan,const struct p1_slpi_view *initial)
{
    /* The normal stop path joins this owner via dsp_lock. Cancellation is
     * checked throughout, including before taking the DSP out of reset. */
    struct smp2p remote;
    struct p1_slpi_view d={0};
    uint32_t state=0,stage=0,node=0,port=0,services=0,observations=0;
    bool linked=false,prepared=false;
    unsigned total=p1_compass_enabled?P1_COMPASS_TICKS:p1_motion_enabled?P1_MOTION_TICKS:200;
    p1_slpi_partition=initial->start;
    aoss.size=0x1000;
    pause_ms=0;
    new_from=STEPS+1;
    need(&smem_lock);need(&aoss);
    p1_slpi_apcs=ml_io_map(0x17c00000,0x1000);
    if (!p1_slpi_apcs || !aoss.base || !smem_lock.base || !step_mailbox() || p1_slpi_cancel) goto out;
    stage=1;
    if (!p1_slpi_directory(&d) || d.start!=initial->start || d.entries ||
        d.bytes!=initial->bytes || d.space!=initial->space || d.line!=initial->line) goto out;
    if (!step_our_item() || !p1_slpi_directory(&d) || d.entries!=3 ||
        d.found[0] || d.found[1]!=sizeof(struct smp2p) || d.found[2]!=32 ||
        d.found[3]!=16384 || d.found[4] || p1_slpi_cancel) goto out;
    stage=2;
    prepared=true;
    if (!p1_slpi_load(blob,plan) || p1_slpi_cancel) goto out;
    stage=3;
    p1_slpi_power=true;
    if (!hakios_raphael_slpi_proxy(true) || p1_slpi_cancel) goto out;
    stage=4;
    if (!mailbox_send("{class: image, res: load_state, name: slpi, val: on}")) goto out;
    p1_slpi_signalled=true;
    stage=5;
    if (p1_slpi_cancel || !p1_slpi_pas(SCM_PAS_AUTH_AND_RESET,SCM_ONE_VALUE,0,0)) goto out;
    dsp_started=true;
    stage=6;
    uint64_t began=now_us();
    for (unsigned i=0;i<15000 && !p1_slpi_cancel;i++) {
        if (dsp_words(&remote)) {
            dsp_listen(&remote);
            state=dsp_state(&remote);
            if (state&(DSP_FATAL|DSP_READY)) break;
        }
        sleep_ms(1);
    }
    tell("P1sensor: state=%u ready_us=%llu agreed=%u\n",state,now_us()-began,(unsigned)smp2p_agreed);
    if (!(state&DSP_READY) || (state&(DSP_FATAL|DSP_STOP_ACK)) || !smp2p_agreed || p1_slpi_cancel) goto out;
    stage=7;
    for (unsigned i=0;i<2000 && !p1_slpi_cancel;i++) {
        if (glink_find()) {stage=8;break;}
        sleep_ms(1);
    }
    if (stage!=8 || p1_slpi_cancel || !step_link()) goto out;
    stage=9;
    linked=glink.agreed && glink.channel[CHANNEL_QRTR].open && !glink.broken;
    if (!linked) goto out;
    if (p1_rpc_enabled) p1_rpc_start();
    bool drained=false;
    if (p1_continuous) {
        if (p1_slpi_cancel || !os_atomic_cmpxchg(&p1_service_phase,P1_PREPARING,P1_SERVING,acq_rel)) goto out;
        tell("P1service: streaming=1 finite=0\n");
    }
    for (;(p1_continuous || observations<total) && !p1_slpi_cancel;observations++) {
        if (p1_continuous && os_atomic_load(&p1_service_phase,acquire)==P1_DRAINING) {
            unsigned streams=0,answered=0;
            uint64_t start=now_us();
            drained=p1_ssc_drain(&streams,&answered);
            tell("P1service: ticks=%u streams=%u answered=%u drained=%u us=%llu\n",
                observations,streams,answered,(unsigned)drained,now_us()-start);
            break;
        }
        if (!dsp_words(&remote) || glink.broken || !glink.channel[CHANNEL_QRTR].open) break;
        state=dsp_state(&remote);
        if (!(state&DSP_READY) || (state&(DSP_FATAL|DSP_STOP_ACK))) break;
        /* Never repeat startup transactions on a wrapped tick counter. */
        if (p1_continuous && observations==0xffffffffu) observations=200;
        p1_ssc_tick(observations);
        p1_sf_interval();
    }
    state=dsp_words(&remote)?dsp_state(&remote):0;
    if ((p1_continuous?drained:observations==total) && !(state&(DSP_FATAL|DSP_STOP_ACK)) && (state&DSP_READY) && glink.agreed &&
        glink.channel[CHANNEL_QRTR].open && !glink.broken && qrtr_hellos && qrtr_out && !p1_slpi_cancel) stage=10;
out:
    if (p1_continuous) os_atomic_store(&p1_service_phase,P1_DRAINED,release);
    if (link_runs) {
        link_wanted=false;
        for (unsigned i=0;i<6000 && link_runs;i++) sleep_ms(1);
    }
    if (!link_runs) for (unsigned i=0;i<sizeof(qrtr_servers)/sizeof(qrtr_servers[0]);i++) {
        if (!qrtr_servers[i].there) continue;
        services++;
        if (qrtr_servers[i].service==0x190) {node=qrtr_servers[i].node;port=qrtr_servers[i].port;}
    }
    if (p1_ssc.enabled && !link_runs) p1_ssc_summary();
    if (p1_rpc_enabled && !link_runs) p1_rpc_summary();
    tell("P1sensor: polls=%u peer=%u broken=%u\n",observations,qrtr_peer,(unsigned)glink.broken);
    tell("P1sensor: stage=%u prepared=%u started=%u state=%u linked=%u hello=%u in=%u out=%u services=%u ssc_node=%u ssc_port=%u cancel=%u\n",
        stage,(unsigned)prepared,(unsigned)dsp_started,state,(unsigned)linked,qrtr_hellos,qrtr_in,qrtr_out,
        services,node,port,(unsigned)p1_slpi_cancel);
    bool clean=p1_slpi_shutdown();
    tell("P1sensor: done=%u clean=%u\n",stage,(unsigned)clean);
}
