/* Raphael NQ-NCI, SE9. Pin list checked by nfc_inputs.py against the
 * captured DT and MiCode pinctrl-sm8150. Never map WEST or CLKREQ.
 * No TLMM writes, VEN changes, I2C transfers or firmware operations. */
enum { P1_NFC_SDA, P1_NFC_SCL, P1_NFC_IRQ, P1_NFC_FIRM, P1_NFC_VEN, P1_NFC_NPINS };
static const struct { unsigned gpio; uint32_t tile; } p1_nfc_pads[]={
    {39,0x03900000},{40,0x03900000},{47,0x03500000},{48,0x03500000},{103,0x03900000}
};
_Static_assert(sizeof(p1_nfc_pads)/sizeof(p1_nfc_pads[0])==P1_NFC_NPINS,"Raphael NFC pins");
struct p1_nfc_pin { vm_offset_t base; uint32_t cfg,io,irq; };
struct p1_nfc {struct p1_nfc_pin pin[P1_NFC_NPINS];};
static bool
p1_nfc_profile(void)
{
    uint32_t v=0;
    static const struct {const char *key;unsigned expected;} req[]={
        {"ufs_write",0},{"ufs",2},{"modem",0},{"p1_rmtfs",1},{"adsp",0},{"ipa_preboot",2}
    };
    const char *const exclude[]={"cam","cam_hall","cam_front_session","p1_slim","sound","mic","btr",
        "p1_av","var_hfs","p1_bus","p1_join","loader_return_after"};
    if (!hakios_is_raphael()) return false;
    for (unsigned i=0;i<sizeof(req)/sizeof(req[0]);++i)
        if (!PE_parse_boot_argn(req[i].key,&v,sizeof(v)) || v!=req[i].expected) return false;
    for (unsigned i=0;i<sizeof(exclude)/sizeof(exclude[0]);++i)
        if (PE_parse_boot_argn(exclude[i],&v,sizeof(v))) return false;
    return true;
}
static bool
p1_nfc_scan(struct p1_nfc *n)
{
    for (unsigned i=0;i<P1_NFC_NPINS;++i) {
        struct p1_nfc_pin *p=&n->pin[i];
        p->base=raphael_camera_map(p1_nfc_pads[i].tile+p1_nfc_pads[i].gpio*0x1000u,0x1000);
        if (!p->base) return false;
        p->cfg=rd(p->base);p->io=rd(p->base+4);p->irq=rd(p->base+8);
    }
    unsigned same=31;
    for (unsigned pass=1;pass<8;++pass) {
        spin_us(100);
        for (unsigned i=0;i<P1_NFC_NPINS;++i) {
            const struct p1_nfc_pin *p=&n->pin[i];
            if (rd(p->base)!=p->cfg || rd(p->base+4)!=p->io || rd(p->base+8)!=p->irq) same&=~(1u<<i);
        }
    }
    for (unsigned i=0;i<P1_NFC_NPINS;++i) {
        const struct p1_nfc_pin *p=&n->pin[i];
        say("P1nfc: pin=%u cfg=%u io=%u irq=%u stable=%u\n",p1_nfc_pads[i].gpio,
            p->cfg,p->io,p->irq,(same>>i)&1u);
    }
    return same==31;
}
static void
p1_nfc_probe(unsigned mode)
{
    if (mode!=1 || !p1_nfc_profile()) return;
    struct p1_nfc n={0};
    bool ok=p1_nfc_scan(&n);
    say("P1nfc: mode=%u stable=%u samples=8 writes=0\n",mode,(unsigned)ok);
}
