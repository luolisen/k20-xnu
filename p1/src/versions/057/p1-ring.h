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
p1_expected_completion(const struct channel *ch,const struct event *e,uint32_t *slot)
{
    uint32_t pending=ch->next-ch->done,at=0;
    /* 0x24 was observed on the physical EE0 GPI NOP in trial 45.
     * GCI uses a different cookie format, which cannot be read as a TRE. */
    if (!ch->started || !pending || pending>=ch->slots || !slot ||
        ch->id!=e->chid || e->type!=0x24 || (e->code!=1 && e->code!=2) ||
        !p1_ring_index(ch->tre_ring.phys,ch->slots,e->xfer,&at) ||
        at!=ch->done%ch->slots || (!ch->to_ipa && e->len>ch->buffer_size)) return false;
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
