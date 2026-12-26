/* Raphael AKM09970 on SE4. See hall_inputs.py for the bound driver, DT,
 * Xiaomi 663db50e and calibration provenance. No motor pin or PWM access.
 * Only take over the idle pin states measured in trial 34. */
extern bool hakios_p1_hall_vote(bool on);
extern void hakios_p1_se4_enter(void);
extern void hakios_p1_se4_leave(void);

struct p1_hall {
    struct raphael_probe_pin pin[4];
    struct raphael_i2c_bus bus;
    bool reset_owned, supply_requested;
};

static bool
p1_hall_pins(struct p1_hall *h)
{
    for (unsigned i = 0; i < 4; ++i) {
        struct raphael_probe_pin *p = h->pin + i;
        p->base = raphael_camera_map(p1_hall_addresses[i], 4096);
        if (!p->base) return false;
        p->cfg = rd(p->base);
        p->io = rd(p->base + 4) & 3u;
        if (p->cfg != 1 || p->io != (i >= 2)) return false;
    }
    spin_us(100);
    for (unsigned i = 0; i < 4; ++i)
        if (rd(h->pin[i].base) != h->pin[i].cfg ||
            (rd(h->pin[i].base + 4) & 3u) != h->pin[i].io) return false;
    h->bus.sda = h->pin[2].base;
    h->bus.scl = h->pin[3].base;
    return true;
}

static bool
p1_hall_open(struct p1_hall *h)
{
    uint32_t vote = 0;
    if (!p1_hall_pins(h) ||
        !hakios_raphael_camera_rpmh_read("ldoc8", 1, &vote) || vote) return false;
    h->reset_owned = true;
    if (!raphael_probe_gpio(&h->pin[0], false)) return false;
    h->supply_requested = true;
    if (!hakios_p1_hall_vote(true)) return false;
    spin_us(20);
    if (!raphael_probe_gpio(&h->pin[0], false)) return false;
    spin_us(50);
    if (!raphael_probe_gpio(&h->pin[0], true)) return false;
    spin_us(100);
    uint8_t reg = 0, id[2] = {0};
    int err = raphael_i2c_transfer(&h->bus, 0x0c, &reg, 1, id, 2);
    bool ok = !err && id[0] == 0x48 && id[1] == 0xc0;
    say("p1hall: WIA rc=%d match=%u\n", err, ok);
    return ok;
}

static bool
p1_hall_close(struct p1_hall *h)
{
    if (!h->reset_owned) return true;
    bool clean = raphael_probe_gpio(&h->pin[0], false);
    if (h->supply_requested && !hakios_p1_hall_vote(false)) clean = false;
    struct raphael_probe_pin *rst = &h->pin[0];
    wr(rst->base + 4, rst->io & 2u);
    wr(rst->base, rst->cfg);
    spin_us(100);
    for (unsigned i = 0; i < 4; ++i) {
        struct raphael_probe_pin *p = h->pin + i;
        if (rd(p->base) != p->cfg || (rd(p->base + 4) & 2) != (p->io & 2)) clean = false;
        if (i >= 2 && !(rd(p->base + 4) & 1)) clean = false;
    }
    uint32_t v = 1;
    return clean && hakios_raphael_camera_rpmh_read("ldoc8", 1, &v) && !v;
}

/* Caller has observed a fresh falling edge, or will discard the result
 * solely to clear a latched DRDY. Motion always requires a fresh edge. */
static bool
p1_hall_convert(struct p1_hall *h, int16_t axes[3])
{
    uint8_t reg = 0x17, b[8] = {0};
    int err = raphael_i2c_transfer(&h->bus, 12, &reg, 1, b, sizeof(b));
    if (err || (b[0] & 1) || (b[1] & 0x83) != 1) {
        say("p1hall: rejected rc=%d flags=%u,%u\n", err, b[0], b[1]);
        return false;
    }
    for (unsigned i = 0; i < 3; i++)
        axes[i] = (int16_t)((uint16_t)b[2+2*i] << 8 | b[3+2*i]);
    return axes[0] || axes[1] || axes[2];
}

/* AK09970_REG_ST_XYZ and MODE_REG from Xiaomi's include/uapi/linux/akm09970.h.
 * Wait for the same falling edge used by the bound Android driver. Polling
 * an already asserted line is insufficient evidence of a new conversion. */
static bool
p1_hall_mode(struct p1_hall *h, bool run)
{
    uint8_t cmd[2] = {0x21, 0x0e}, back = 0;
    if (!run) {
        if (raphael_i2c_transfer(&h->bus, 12, cmd, 1, &back, 1)) return false;
        cmd[1] = back & ~0x0fu;
    }
    return !raphael_i2c_transfer(&h->bus, 12, cmd, 2, NULL, 0) &&
        !raphael_i2c_transfer(&h->bus, 12, cmd, 1, &back, 1) && back == cmd[1];
}

static bool
p1_hall_sample(struct p1_hall *h, int16_t axes[3])
{
    vm_offset_t irq = h->pin[1].base + 4;
    uint64_t start = ios_ms();
    bool armed = false, edge = false;
    for (unsigned n = 0; n < 2000 && ios_ms() - start < 100; n++) {
        if (rd(irq) & 1) armed = true;
        else if (armed) { edge = true; break; }
        else if (!n) {
            /* DRDY remains asserted until the data register is read.
             * A first conversion may already be pending on entry (165).
             * Discard it once, then require a real high -> low transition
             * inside the original timeout. Never use this on the fly. */
            int16_t stale[3]={0};
            if (!p1_hall_convert(h,stale)) return false;
            say("p1hall: cleared pending DRDY, awaiting fresh edge\n");
        }
        spin_us(50);
    }
    if (!edge) {
        say("p1hall: no fresh falling edge armed=%u level=%u\n", armed, rd(irq)&1);
        return false;
    }
    return p1_hall_convert(h,axes);
}

static bool
p1_hall_fresh(struct p1_hall *h)
{
    bool ok = p1_hall_mode(h, true);
    uint64_t began = ios_ms();
    for (unsigned i = 0; i < 8 && ok; i++) {
        int16_t axes[3] = {0};
        ok = p1_hall_sample(h, axes);
        if (ok) say("p1hall-private: index=%u ms=%llu xyz=%d,%d,%d\n",
            i, ios_ms() - began, axes[0], axes[1], axes[2]);
    }
    bool down = p1_hall_mode(h, false);
    say("p1hall: conversions=%u powerdown=%u\n", ok, down);
    return ok && down;
}

static bool
p1_hall_probe(unsigned stage)
{
    if (stage != 2 && stage != 3) return false;
    struct p1_hall h = {0};
    hakios_p1_se4_enter();
    bool ok = p1_hall_open(&h);
    if (ok && stage == 3) ok = p1_hall_fresh(&h);
    bool clean = p1_hall_close(&h);
    hakios_p1_se4_leave();
    say("p1hall: stage=%u ready=%u restore=%u motor=0\n", stage, ok, clean);
    return ok && clean;
}
