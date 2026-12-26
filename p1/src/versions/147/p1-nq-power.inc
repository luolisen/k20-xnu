/* MiCode 663db50e, drivers/nfc/nq-nci.c: nfc_ioctl_power_states(0,1).
 * Only for the observed enabled boot configuration. Do not switch CLKREQ,
 * invoke eSE paths, drive FIRM high, or enter the firmware loader.
 * Only the VEN latch is cycled. FIRM is held low during both transitions. */
static bool
p1_nq_low(const struct p1_nfc_pin *p)
{
    return rd(p->base)==(p->cfg|512u) && !rd(p->base+4) && rd(p->base+8)==p->irq;
}

static void p1_nq_poll(struct p1_nci *);
static bool
p1_nq_cycle(struct p1_nci *s,bool poll)
{
    const struct p1_nfc_pin firm=s->hw.pin[P1_NFC_FIRM],ven=s->hw.pin[P1_NFC_VEN];
    if (!p1_nci_baseline(&s->hw) || !p1_nci_pads(&s->hw,true)) return false;
    bool off=false,normal=false,enabled=false,ok=false;
    /* The existing FIRM output latch and its input level are both zero. */
    wr(firm.base,firm.cfg|512u);
    s->hw.pin[P1_NFC_FIRM].cfg=firm.cfg|512u;
    spin_us(10000);
    if (p1_nq_low(&firm) && p1_nci_pads(&s->hw,true)) {
        wr(ven.base+4,0);
        spin_us(10000);
        off=rd(ven.base)==ven.cfg && !rd(ven.base+4) && rd(ven.base+8)==ven.irq;
        /* Normal power-on holds FIRM low for an additional 10 ms. */
        spin_us(10000);
        normal=p1_nq_low(&firm);
        if (normal && rd(ven.base)==ven.cfg && rd(ven.base+8)==ven.irq) {
            wr(ven.base+4,ven.io&2);
            spin_us(10000);
            enabled=p1_nci_pads(&s->hw,true);
        }
    }
    if (off && normal && enabled) ok=p1_nci_core(s);
    if (ok && poll) p1_nq_poll(s);
    /* Original FIRM was a GPIO input with pull-down. */
    wr(firm.base,firm.cfg);
    s->hw.pin[P1_NFC_FIRM]=firm;
    spin_us(5);
    s->restored=s->restored && p1_nci_pads(&s->hw,false);
    say("P1nq: off=%u normal=%u enabled=%u returned=%u ven=%u firm=%u irq=%u\n",
        (unsigned)off,(unsigned)normal,(unsigned)enabled,(unsigned)s->restored,
        rd(ven.base+4),rd(firm.base+4),rd(s->hw.pin[P1_NFC_IRQ].base+4));
    return ok;
}
