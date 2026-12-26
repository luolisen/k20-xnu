/* Private RAM-only interface for the Raphael LOC receiver.
 * Integer IEEE encodings keep floating point out of XNU. No satellite
 * identifiers or raw sentences cross this interface. */
#ifndef P1_GNSS_H
#define P1_GNSS_H
#define P1_GNSS_VERSION 1u
#define P1_GNSS_MAX_AGE_US 5000000ull
#define P1_GNSS_RTC_WINDOW_MS 15000ull
struct p1_gnss_sample {
    uint32_t version,sequence,reports,lists;
    uint32_t status,tech,used,fixes;
    uint32_t visible,tracking,signal,search;
    uint32_t observations,fresh,peak10,systems;
    uint32_t accuracy,valid,clock_rejects,engine;
    uint64_t received_us,utc_ms,lat_bits,lon_bits;
};
_Static_assert(sizeof(struct p1_gnss_sample)==112,"Raphael location ABI");
static inline bool p1_gnss_current(uint64_t utc,uint64_t now) {
    return now && utc && (utc>now?utc-now:now-utc)<=P1_GNSS_RTC_WINDOW_MS;
}
static inline void p1_gnss_clear_fix(struct p1_gnss_sample *s) {
    s->utc_ms=s->lat_bits=s->lon_bits=0;
    s->accuracy=s->valid=0;
}
static inline bool p1_gnss_live(const struct p1_gnss_sample *s,uint64_t now) {
    return s->version==P1_GNSS_VERSION && s->sequence && s->engine==1 &&
        s->received_us && now>=s->received_us && now-s->received_us<=P1_GNSS_MAX_AGE_US;
}
static inline bool p1_gnss_position(const struct p1_gnss_sample *s,uint64_t rtc_ms) {
    return s->version==P1_GNSS_VERSION && s->engine==1 && s->sequence &&
        s->valid==1 && s->fixes && !s->status && s->used && (s->tech&1) && !(s->tech&0x830) &&
        s->accuracy>=0x00800000u && s->accuracy<0x7f800000u &&
        (s->lat_bits&0x7fffffffffffffffull)<=0x4056800000000000ull &&
        (s->lon_bits&0x7fffffffffffffffull)<=0x4066800000000000ull &&
        p1_gnss_current(s->utc_ms,rtc_ms);
}
#endif
