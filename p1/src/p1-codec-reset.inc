/* RAM modes 7 through 10. The live DT and MiCode inputs checked by tavil_wake.py
 * select GPIO143, with sleep=GPIO output low 2 mA/no pull and active=
 * GPIO output high 8 mA/pull-down. No reset if the line is already high,
 * if an IRQ is active, or if the captured idle state no longer matches.
 * Mode 7 issues no codec register writes. Always return the pin before dropping the vote. */
extern bool hakios_raphael_tavil_vote(bool, unsigned *);
extern bool hakios_raphael_codec_supply(unsigned, uint32_t [6]);
enum { P1_W_OK, P1_W_MAP, P1_W_PIN, P1_W_VOTE, P1_W_SUPPLY, P1_W_SERVICE,
       P1_W_LOW, P1_W_HIGH, P1_W_RESTORE, P1_W_RELEASE };

static bool
p1_codec_granted(struct p1_ngd_session *s)
{
    lck_mtx_lock(&p1_slim_lock);
    bool ok=p1_ngd_granted(s);
    lck_mtx_unlock(&p1_slim_lock);
    return ok;
}

static bool
p1_codec_power(unsigned stage)
{
    uint32_t a[6]={0}, b[6]={0};
    bool first=hakios_raphael_codec_supply(0,a);
    bool second=hakios_raphael_codec_supply(1,b);
    /* Require the complete identities and status bytes actually seen on
     * this phone. The BOB value is the aggregate reported by the PMIC.
     * Never try to force it down or change an existing consumer's request. */
    bool ok=first && second && a[0]==3 && a[1]==10 && a[2]==150 &&
        a[3]==1800 && a[4]==1800 && a[5]==6 && b[0]==41 && b[1]==5 &&
        b[2]==134 && b[3]==b[4] && b[3]>=3300 && b[3]<=4000 && b[5]==6;
    tell("P1rail: stage=%u checked=%u a=%u/%u/%u/%u b=%u/%u/%u/%u\n",
        stage,(unsigned)ok,a[2],a[3],a[4],a[5],b[2],b[3],b[4],b[5]);
    return ok;
}

static bool
p1_codec_pin_is(vm_offset_t pin, uint32_t cfg, uint32_t out)
{
    uint32_t io=rd(pin+4);
    return rd(pin)==cfg && (io&~1u)==out && rd(pin+8)==226;
}

static unsigned
p1_tavil_wake(struct p1_ngd_session *s)
{
    const uint32_t page=0x03000000u+0x00d00000u+143u*0x1000u;
    const uint32_t low=1u<<9,active=low|(3u<<6)|1u;
    vm_offset_t base=ml_io_map_unmappable(page & ~0x3fffu,0x4000u,VM_WIMG_IO);
    vm_offset_t pin=base+(page & 0x3fffu);
    unsigned code=P1_W_MAP, reads=0, writes=0, dirty=0;
    bool claimed=false, armed=false, high=false, invoked=false, restored=false, released=false;
    uint32_t cfg=0, io=0, irq=0;
    if (!base) goto done;
    cfg=rd(pin);io=rd(pin+4);irq=rd(pin+8);
    if (cfg!=1 || io || irq!=226) { code=P1_W_PIN; goto done; }
    if (!p1_codec_granted(s)) { code=P1_W_SERVICE; goto done; }
    claimed=hakios_raphael_tavil_vote(true,&dirty);
    if (!claimed || dirty!=7) { code=P1_W_VOTE; goto done; }
    sleep_ms(1);
    if (!p1_codec_power(0)) { code=P1_W_SUPPLY; goto done; }
    if (!p1_codec_granted(s)) { code=P1_W_SERVICE; goto done; }
    if (!p1_codec_pin_is(pin,cfg,0) || rd(pin+4)) { code=P1_W_PIN; goto done; }
    armed=true;
    wr(pin+4,0);++writes;settle();
    if (rd(pin+4)) { code=P1_W_LOW; goto done; }
    wr(pin,low);++writes;settle();
    sleep_ms(20);
    if (!p1_codec_pin_is(pin,low,0) || rd(pin+4)) { code=P1_W_LOW; goto done; }
    if (!p1_codec_power(1)) { code=P1_W_SUPPLY; goto done; }
    if (!p1_codec_granted(s)) { code=P1_W_SERVICE; goto done; }
    wr(pin,active);++writes;settle();
    if (!p1_codec_pin_is(pin,active,0) || rd(pin+4)) { code=P1_W_HIGH; goto done; }
    wr(pin+4,2);++writes;settle();
    sleep_ms(20);
    high=p1_codec_pin_is(pin,active,2) && rd(pin+4)==3;
    if (!high) { code=P1_W_HIGH; goto done; }
    if (!p1_codec_power(2)) { code=P1_W_SUPPLY; goto done; }
    if (!p1_codec_granted(s)) { code=P1_W_SERVICE; goto done; }
    invoked=true;
    tell("P1tavil: pin valid=1 cfg=%u io=%u irq=%u writes=4\n",rd(pin),rd(pin+4),rd(pin+8));
    reads=p1_tavil_identify(s);
    code=P1_W_OK;
done:
    if (armed) {
        /* The GPIO and RPMh are independent of the DSP. A service loss
         * cancels SLIMbus access, but must not prevent this rollback. */
        for (unsigned attempt=0;attempt<2 && !restored;++attempt) {
            wr(pin+4,0);++writes;settle();
            if (rd(pin+4)&2u) continue;
            wr(pin,low);++writes;settle();
            sleep_ms(20);
            if (!p1_codec_pin_is(pin,low,0) || rd(pin+4)) continue;
            wr(pin,cfg);++writes;settle();
            restored=p1_codec_pin_is(pin,cfg,0) && !rd(pin+4);
        }
        if (!restored) code=P1_W_RESTORE;
    }
    if (claimed || dirty) {
        if (!armed || restored) {
            released=hakios_raphael_tavil_vote(false,&dirty);
            if (!released && dirty) released=hakios_raphael_tavil_vote(false,&dirty);
            if (!released || dirty) code=P1_W_RELEASE;
        }
    }
    if (base) ml_io_unmap(base,0x4000u);
    if (p1_slim_mode==10 && (code || !restored || !released || dirty)) p1_input_path_safe=false;
    tell("P1reset: code=%u pre=%u/%u/%u claimed=%u armed=%u high=%u invoked=%u writes=%u restored=%u release=%u dirty=%u\n",
        code,cfg,io,irq,(unsigned)claimed,(unsigned)armed,(unsigned)high,(unsigned)invoked,writes,
        (unsigned)restored,(unsigned)released,dirty);
    return reads;
}
