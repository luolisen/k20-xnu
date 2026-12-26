/* EE0 belongs to one session. Track ownership before issuing each pair
 * allocation. Do not tear down pre-existing resources or free DMA pages
 * while a command can still complete. Mask restoration is last. */
static const uint32_t p1_ee_regs[]={CNTXT_INTSET,CNTXT_SRC_CH_IRQ_MSK,CNTXT_SRC_EV_CH_IRQ_MSK,
    CNTXT_GLOB_IRQ_EN,CNTXT_SRC_IEOB_IRQ_MSK,CNTXT_GSI_IRQ_EN,CNTXT_TYPE_IRQ_MSK};
#define P1_EE_REGS (sizeof(p1_ee_regs)/sizeof(p1_ee_regs[0]))
static struct {
    uint32_t masks[P1_EE_REGS],owned;
    bool active,attempted;
} p1_ee;
static bool
p1_ee_end(void)
{
    if (!p1_ee.active) return !p1_ee.owned;
    ready=false;prepared=false;
    for (unsigned n=4;n>0;n--) {
        unsigned i=n-1u;
        if (!(p1_ee.owned&(1u<<i))) continue;
        struct channel *ch=channels[i];
        bool ok=p1_gsi_release(ch);
        hakios_tl("p1ee: release index=%u ch=%u ev=%u ok=%u errors=%llu\n",
            i,channel_state(ch),event_ring_state(ch),ok,ch->errors);
        if (ok) p1_ee.owned&=~(1u<<i);
    }
    bool ok=!p1_ee.owned;
    if (ok) {
        for (unsigned i=0;i<P1_EE_REGS;i++) {
            gsi_wr(p1_ee_regs[i],p1_ee.masks[i]);
            if (gsi_rd(p1_ee_regs[i])!=p1_ee.masks[i]) ok=false;
        }
    }
    if (ok) p1_ee.active=false;
    hakios_tl("p1ee: clean=%u owned=%u masks=%u hw=%#x error_irq=%u\n",
        ok,p1_ee.owned,ok,gsi_rd(ERROR_LOG),gsi_rd(CNTXT_GLOB_IRQ_STTS)&1);
    return ok;
}
static bool
p1_ee_begin(void)
{
    if (p1_ee.active || p1_ee.attempted || p1_ee.owned || !gsi_regs || prepared || ready) return false;
    p1_ee.attempted=true;
    if (!p1_gsi_unused()) return false;
    for (unsigned i=0;i<4;i++) {
        const struct channel *ch=channels[i];
        if (!p1_dma_ring_memory(ch)) return false;
        for (unsigned j=0;j<i;j++) {
            const struct channel *other=channels[j];
            if (ch->id==other->id || ch->ring_id==other->ring_id ||
                ch->event_ring.phys==other->tre_ring.phys || ch->event_ring.phys==other->event_ring.phys ||
                ch->tre_ring.phys==other->tre_ring.phys || ch->tre_ring.phys==other->event_ring.phys) return false;
        }
    }
    for (unsigned i=0;i<P1_EE_REGS;i++) p1_ee.masks[i]=gsi_rd(p1_ee_regs[i]);
    p1_ee.active=true;
    gsi_interrupts_off();
    for (unsigned i=0;i<4;i++) {
        struct channel *ch=channels[i];
        if (event_ring_state(ch) || channel_state(ch)) goto fail;
        p1_ee.owned|=1u<<i;
        bool ok=channel_setup(ch);
        hakios_tl("p1ee: setup index=%u id=%u event=%u ch=%u ev=%u ok=%u\n",
            i,ch->id,ch->ring_id,channel_state(ch),event_ring_state(ch),ok);
        if (!ok || gsi_rd(ERROR_LOG) || (gsi_rd(CNTXT_GLOB_IRQ_STTS)&1)) goto fail;
    }
    return true;
fail:
    (void)p1_ee_end();
    return false;
}
bool p1_four_rings(void);
bool
p1_four_rings(void)
{
    if (prepared || ready || gsi_regs || ipa_regs || PAGE_SIZE!=RECEIVE_BUFFER) return false;
    gsi_regs=ml_io_map(GSI_PHYS_DEFAULT+GSI_FROM,GSI_SIZE);
    if (!gsi_regs) return false;
    for (unsigned i=0;i<4;i++) if (!channel_memory(channels[i])) return false;
    if (!p1_ee_begin()) return false;
    /* No endpoint register writes, transfer doorbells or start commands. */
    bool pass=p1_ee_end() && !gsi_rd(ERROR_LOG) && !(gsi_rd(CNTXT_GLOB_IRQ_STTS)&1);
    hakios_tl("p1ee: four pairs released=%u starts=0 transfers=0\n",pass);
    return pass;
}
