/* GSI GPI rings, EE0 on this Raphael. Always validate the whole address
 * and the expected outstanding slot before touching its DMA buffer. */
#ifndef P1_RING_H
#define P1_RING_H
static bool
p1_ring_index(uint64_t base,uint32_t slots,uint64_t addr,uint32_t *index)
{
    if (!base || !index || !slots || (slots&(slots-1)) || slots>PAGE_SIZE/ELEMENT_SIZE ||
        (base&(ELEMENT_SIZE-1)) || base>=(1ull<<36) ||
        (uint64_t)slots*ELEMENT_SIZE>(1ull<<36)-base || addr<base) return false;
    uint64_t offset=addr-base;
    if (offset>=(uint64_t)slots*ELEMENT_SIZE || offset%ELEMENT_SIZE) return false;
    *index=(uint32_t)(offset/ELEMENT_SIZE);
    return true;
}
static bool
p1_matches_slot(const struct channel *ch,const struct event *e,uint32_t *at)
{
    uint32_t pending=ch->next-ch->done;
    return ch->started && ch->tre_ring.virt && pending && pending<ch->slots &&
        p1_ring_index(ch->tre_ring.phys,ch->slots,e->xfer,at) && *at==ch->done%ch->slots;
}
static bool
p1_expected_completion(const struct channel *ch,const struct event *e,uint32_t *slot)
{
    uint32_t at=0;
    if (!slot || !p1_matches_slot(ch,e,&at) || ch->id!=e->chid ||
        (e->code!=1 && e->code!=2)) return false;
    /* Look at the submitted descriptor only after the full address and
     * outstanding sequence match. GCI (0x28) has a cookie, not a TRE.
     * MiCode GPI XFER=0x22, Raphael trials 45/55 NOP and 60 immediate. */
    const struct tre *t=(const struct tre *)ch->tre_ring.virt+at;
    if (t->reserved) return false;
    switch (t->flags>>16) {
    case 2:
        if (ch->command || e->type!=0x22 || !t->len_opcode ||
            t->len_opcode>ch->buffer_size || e->len>t->len_opcode) return false;
        break;
    case 3:
        if (!ch->command || !ch->to_ipa || e->type!=0x23 || !t->len_opcode ||
            !t->addr || e->len!=1) return false;
        break;
    case 4:
        if (!ch->command || !ch->to_ipa || e->type!=0x24 ||
            t->addr || t->len_opcode || e->len) return false;
        break;
    default: return false;
    }
    *slot=at;
    return true;
}
static bool
p1_dma_ring_memory(const struct channel *ch)
{
    uint32_t index=0;
    return ch->tre_ring.virt && ch->event_ring.virt && ch->tre_ring.phys!=ch->event_ring.phys &&
        !((ch->tre_ring.phys|ch->event_ring.phys)&(PAGE_SIZE-1)) &&
        p1_ring_index(ch->tre_ring.phys,ch->slots,ch->tre_ring.phys,&index) &&
        p1_ring_index(ch->event_ring.phys,ch->slots,ch->event_ring.phys,&index);
}
#endif
