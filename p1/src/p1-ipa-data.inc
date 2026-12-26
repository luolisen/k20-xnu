/* MiCode 663db50e, IPA 4.1. The only caller of the standalone SRAM
 * diagnostic is the PAS owner before MPSS. A live peer owns its own part
 * of SRAM. Never replay the diagnostic snapshot over a live modem. */
#define P1_TBL_FIRST 0x280u
#define P1_TBL_END   0x7d0u
#define P1_TBL_WORDS ((P1_TBL_END-P1_TBL_FIRST)/4u)
#define P1_ROUTE     0x48u
extern bool p1_ipa_window(vm_offset_t *,vm_offset_t *);
extern bool p1_ipa_healthy(void);
bool p1_ipa_tables_probe(void);
bool raphael_ipa_data_start(void);
void raphael_ipa_data_stop(void);
static struct {
    vm_offset_t sram;
    uint32_t before[P1_TBL_WORDS];
    bool attempted,probe,snapshot;
} p1_data;

/* No readback outside of table headers, table data and their guards. */
static uint32_t
p1_sram_rd(unsigned off)
{
    return *(volatile uint32_t *)(p1_data.sram+off);
}
static bool
p1_table_snapshot(void)
{
    if (!p1_data.probe || !p1_data.sram || p1_data.snapshot || !p1_ipa_healthy()) return false;
    for (unsigned i=0;i<P1_TBL_WORDS;i++) {
        unsigned off=P1_TBL_FIRST+4*i;
        uint32_t v=p1_sram_rd(off);
        bool guard=(off<0x688u && (off&0x7fu)<8u) || off>=0x7c8u;
        if (v!=(guard?0xdeadbeef:0)) {
            hakios_tl("p1data: initial SRAM mismatch index=%u guard=%u\n",i,guard);
            return false;
        }
        p1_data.before[i]=v;
    }
    p1_data.snapshot=true;
    return true;
}
static bool
p1_tables_match(void)
{
    if (!p1_data.snapshot || !p1_ipa_healthy()) return false;
    /* Build expectations independently of the packed command flags.
     * All eight tables, the unused tails, the header and ten guard pairs. */
    unsigned matches=0,bad=P1_TBL_WORDS,guards=0;
    for (unsigned i=0;i<P1_TBL_WORDS;i++) {
        unsigned off=P1_TBL_FIRST+4*i;
        uint32_t expected=p1_data.before[i];
        if (off<0x688u) {
            unsigned group=(off-P1_TBL_FIRST)/0x80u,delta=off&0x7fu;
            if (delta<8u) guards++;
            else {
                unsigned word=(delta-8u)/8u;
                uint64_t ref=0;
                if (group<4) {
                    if (!word) ref=0x79eull; /* 0,1,2,3,6,7,8,9 in bits 1..10 */
                    else if (word<=8) ref=table.phys;
                } else ref=table.phys;
                expected=(uint32_t)(ref>>((off&4u)?32:0));
            }
        } else if (off>=0x7c8u) guards++;
        if (p1_sram_rd(off)==expected) matches++;
        else if (bad==P1_TBL_WORDS) bad=i;
    }
    hakios_tl("p1data: SRAM words=%u matched=%u guards=%u bad_index=%u\n",
        P1_TBL_WORDS,matches,guards,bad);
    return matches==P1_TBL_WORDS && guards==20u && p1_ipa_healthy();
}
static bool
p1_tables_restore(void)
{
    if (!p1_data.snapshot) return true;
    if (!p1_data.probe || p1_ee.active || p1_ee.owned || !p1_ipa_healthy()) return false;
    unsigned changed=0;
    for (unsigned i=0;i<P1_TBL_WORDS;i++) {
        unsigned off=P1_TBL_FIRST+4*i;
        if (p1_sram_rd(off)==p1_data.before[i]) continue;
        *(volatile uint32_t *)(p1_data.sram+off)=p1_data.before[i];
        changed++;
    }
    P1_IPA_BARRIER();
    ipa_wr(IPA_FILT_ROUT_HASH_FLUSH,0x1111u);
    for (unsigned i=0;i<P1_TBL_WORDS;i++)
        if (p1_sram_rd(P1_TBL_FIRST+4*i)!=p1_data.before[i]) return false;
    hakios_tl("p1data: SRAM restored=%u changed=%u\n",P1_TBL_WORDS,changed);
    p1_data.snapshot=false;
    return true;
}
static bool
p1_quiet(void)
{
    return gsi_regs && !gsi_rd(ERROR_LOG) && !(gsi_rd(CNTXT_GLOB_IRQ_STTS)&1) && p1_ipa_healthy();
}
static bool
p1_start_pair(unsigned index)
{
    if (index>=4 || !p1_ee.active || !(p1_ee.owned&(1u<<index)) ||
        (p1_data.probe && index>1) || !p1_quiet()) return false;
    struct channel *ch=channels[index];
    if (ch->started || channel_state(ch)!=CH_STATE_ALLOCATED ||
        event_ring_state(ch)!=EV_STATE_ALLOCATED) {
        hakios_tl("p1data: prestart index=%u ch=%u ev=%u busy=%u\n",
            index,channel_state(ch),event_ring_state(ch),ch->started);
        return false;
    }
    if (!endpoint_program(ch)) {
        hakios_tl("p1data: endpoint rejected index=%u registers=%u\n",index,p1_registers.count);
        return false;
    }
    if (!gsi_command(ch,false,GSI_CH_START,CH_STATE_STARTED)) return false;
    ch->started=true;
    /* Vendor gsi_start_channel: program high doorbell before the first low
     * write, even for a receive channel immediately filled with buffers. */
    gsi_wr(CH_DOORBELL(ch->id)+4,(uint32_t)(ch->tre_ring.phys>>32));
    bool lo=gsi_rd(EV_CNTXT(ch->ring_id,4))==(uint32_t)ch->event_ring.phys;
    bool hi=gsi_rd(EV_CNTXT(ch->ring_id,5))==(uint32_t)(ch->event_ring.phys>>32);
    bool quiet=p1_quiet();
    if (!quiet || !lo || !hi) {
        hakios_tl("p1data: pointer rejected index=%u lo=%u hi=%u quiet=%u\n",index,lo,hi,quiet);
        return false;
    }
    if (!ch->to_ipa) {
        for (uint32_t slot=0;slot+1u<ch->slots;slot++) receive_post(ch,slot);
        channel_doorbell(ch);
    }
    bool ok=p1_quiet() && channel_state(ch)==CH_STATE_STARTED;
    hakios_tl("p1data: start index=%u ch=%u posted=%u ok=%u\n",index,ch->id,ch->next,ok);
    return ok;
}
/* Call under ipa_lock. Pages stay pinned through PAS shutdown. If the
 * hardware did not release an object, leave its endpoint state intact. */
static bool
p1_data_finish(void)
{
    ready=prepared=false;
    if (!p1_data.attempted) return true;
    bool ee=p1_ee_end();
    bool ep=ee && p1_endpoint_restore();
    bool sram=ee && p1_tables_restore();
    bool hw=ee && p1_quiet();
    hakios_tl("p1data: end ee=%u endpoints=%u sram=%u hw=%u completed=%u wan_tx=%u wan_rx=%u\n",
        ee,ep,sram,hw,command.done,modem_tx.next,modem_rx.next);
    return ee && ep && sram && hw;
}
static bool
p1_data_prepare(bool probe)
{
    if (prepared || ready || p1_ee.active || p1_data.attempted || gsi_regs || ipa_regs ||
        PAGE_SIZE!=RECEIVE_BUFFER) return false;
    uint32_t off=0;
    if (PE_parse_boot_argn("modem_ipa_data_off",&off,sizeof off) && off) return false;
    off=0;
    trace=PE_parse_boot_argn("modem_ipa_data_trace",&off,sizeof off) && off;
    p1_data.attempted=true;p1_data.probe=probe;
    unsigned step=1;
    if (!p1_ipa_window(&ipa_regs,&p1_data.sram) || !ipa_regs || !p1_data.sram) goto bad;
    gsi_regs=ml_io_map(GSI_PHYS_DEFAULT+GSI_FROM,GSI_SIZE);
    if (!gsi_regs || !(gsi_rd(GSI_STATUS)&1u)) goto bad;
    uint32_t shared=ipa_rd(IPA_SHARED_MEM_SIZE);
    mem_offset=8u*(shared>>16);
    if (mem_offset || (shared&0xffff)*8u!=0x2800u) goto bad;
    step=2;
    if (!dma_page(&table) || !dma_page(&zero) || table.phys==zero.phys) goto bad;
    for (unsigned i=0;i<4;i++) if (!channel_memory(channels[i])) goto bad;
    step=3;
    if (!p1_ee_begin()) goto bad;
    step=4;
    if (probe && !p1_table_snapshot()) goto bad;
    step=5;
    if (!p1_start_pair(0)) goto bad;
    /* ipa.c sets the command pipe up first, then header, routes,
     * filters and the exception route, then connects the LAN consumer. */
    step=7;
    if (!tables_setup() || command.done!=5 || command.events!=5 || command.errors || !p1_quiet()) goto bad;
    step=8;
    if (probe && !p1_tables_match()) goto bad;
    step=9;
    if (!p1_endpoint_set(P1_ROUTE,((uint32_t)lan_rx.endpoint<<1) |
        ((uint32_t)lan_rx.endpoint<<17) | (1u<<24)) || !p1_quiet()) goto bad;
    step=6;
    if (!p1_start_pair(1)) goto bad;
    prepared=true;
    hakios_tl("p1data: prepared probe=%u commands=%u events=%u registers=%u\n",
        probe,command.done,command.events,p1_registers.count);
    return true;
bad:
    hakios_tl("p1data: failed step=%u commands=%u events=%u errors=%llu\n",
        step,command.done,command.events,command.errors);
    (void)p1_data_finish();
    return false;
}
bool
p1_ipa_tables_probe(void)
{
    lck_mtx_lock(&ipa_lock);
    bool pass=p1_data_prepare(true);
    if (pass) pass=p1_data_finish();
    hakios_tl("p1data: isolated tables=%u\n",pass);
    lck_mtx_unlock(&ipa_lock);
    return pass;
}
bool
hakios_ipa_data_setup(void)
{
    lck_mtx_lock(&ipa_lock);
    bool ok=(prepared && !p1_data.probe) || p1_data_prepare(false);
    lck_mtx_unlock(&ipa_lock);
    return ok;
}
bool
raphael_ipa_data_start(void)
{
    lck_mtx_lock(&ipa_lock);
    if (prepared && !ready && !p1_data.probe) {
        if (p1_start_pair(2) && p1_start_pair(3) && p1_quiet()) ready=true;
        else (void)p1_data_finish();
    }
    bool ok=ready;
    lck_mtx_unlock(&ipa_lock);
    return ok;
}
void
raphael_ipa_data_stop(void)
{
    lck_mtx_lock(&ipa_lock);
    if (prepared || ready || p1_ee.active || p1_registers.count) (void)p1_data_finish();
    lck_mtx_unlock(&ipa_lock);
}
