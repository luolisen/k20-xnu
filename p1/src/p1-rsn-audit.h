/* Decode a copy of a scan result independently of lx_80211.c. Never used
 * to allow an association. Only standard OUI selectors below 32 are
 * represented. Do not report a partial set or read out PMKIDs. */
#ifndef P1_RSN_AUDIT_H
#define P1_RSN_AUDIT_H
struct p1_rsn_summary {
    unsigned group, pair_mask, akm_mask, caps, pairs, akms;
};

static inline bool
p1_rsn_selector(const uint8_t *p)
{
    return !p[0] && p[1] == 0x0f && p[2] == 0xac && p[3] < 32;
}

static inline bool
p1_rsn_decode(const uint8_t *ies, unsigned n, struct p1_rsn_summary *out)
{
    const uint8_t *r = NULL;
    unsigned len = 0;
    struct p1_rsn_summary s = { 0 };
    if (!ies || !out || n > HAKIOS_STA_ELEMENTS_MOST) return false;
    while (n) {
        if (n < 2 || ies[1] > n - 2) return false;
        unsigned step = 2u + ies[1];
        if (*ies == 48) {
            if (r) return false;
            r = ies + 2;
            len = ies[1];
        }
        n -= step;
        ies += step;
    }
    if (!r || len < 18 || r[0] != 1 || r[1] || !p1_rsn_selector(r + 2)) return false;
    s.group = r[5];
    unsigned off = 6;
    for (unsigned list = 0; list < 2; ++list) {
        if (len - off < 2) return false;
        unsigned count = r[off] | (r[off + 1] << 8);
        off += 2;
        if (!count || count > (len - off) / 4) return false;
        unsigned mask = 0;
        for (unsigned i = 0; i < count; ++i, off += 4) {
            if (!p1_rsn_selector(r + off)) return false;
            mask |= 1u << r[off + 3];
        }
        if (!list) { s.pairs = count; s.pair_mask = mask; }
        else { s.akms = count; s.akm_mask = mask; }
    }
    if (off != len) {
        if (len - off < 2) return false;
        s.caps = r[off] | (r[off + 1] << 8);
        off += 2;
    }
    if (off != len) {
        if (len - off < 2) return false;
        unsigned count = r[off] | (r[off + 1] << 8);
        off += 2;
        if (count > (len - off) / 16) return false;
        off += count * 16;
        if (off != len && (len - off != 4 || !p1_rsn_selector(r + off))) return false;
    }
    *out = s;
    return true;
}

struct p1_rsn_match {
    const struct hakios_sta_join *request;
    unsigned matches, frequency;
    bool valid;
    struct p1_rsn_summary summary;
};

static inline void
p1_rsn_heard(const struct hakios_sta_bss *b, void *ctx)
{
    struct p1_rsn_match *m = ctx;
    const struct hakios_sta_join *q = m->request;
    const uint8_t zero[6] = { 0 };
    if (!q->ssid_length || q->ssid_length > sizeof(q->ssid) || b->ssid_length != q->ssid_length ||
        memcmp(b->ssid, q->ssid, q->ssid_length) ||
        (memcmp(q->bssid, zero, sizeof(zero)) && memcmp(b->bssid, q->bssid, sizeof(zero)))) return;
    /* Multiple BSSs with the same name are ambiguous. Publish no selectors. */
    if (++m->matches != 1) {
        m->valid = false;
        return;
    }
    m->valid = p1_rsn_decode(b->elements, b->elements_length, &m->summary);
    m->frequency = b->frequency;
}
#endif
