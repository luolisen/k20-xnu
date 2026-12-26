/* ABI of the Raphael RAM-only motion service. Factory-adjusted physical
 * samples already use Android device axes. No calibration reset or write. */
#ifndef P1_MOTION_H
#define P1_MOTION_H
#define P1_MOTION_VERSION 2u
#define P1_MOTION_DEPTH 32u
#define P1_MOTION_SOURCES 5u
#define P1_MOTION_TICKS 1400u
#define P1_COMPASS_TICKS 1800u
#define P1_MOTION_CTL "kern.p1_motion"
struct p1_motion_cal {
    uint64_t hub;
    uint32_t bias[3],scale[3],matrix[9]; /* binary32 bits */
    uint32_t flags,quality,revision;
};
struct p1_motion_sample {
    uint64_t time,hub;
    uint32_t bits[3],quality;
};
struct p1_motion_rotation {
    uint64_t time,hub;
    uint32_t xyzw[4],quality,reserved;
};
struct p1_motion_ring {
    uint32_t version,online;
    uint32_t written[P1_MOTION_SOURCES],batches[P1_MOTION_SOURCES];
    struct p1_motion_cal correction[2]; /* gyroscope, magnetic field */
    struct p1_motion_sample values[P1_MOTION_SOURCES][P1_MOTION_DEPTH];
    struct p1_motion_cal history[2][P1_MOTION_DEPTH];
    uint32_t rotated[2]; /* geomag_rv (ENU), game_rv (arbitrary heading) */
    struct p1_motion_rotation rotation[2][P1_MOTION_DEPTH];
};
_Static_assert(sizeof(struct p1_motion_cal)==80,"calibration ABI");
_Static_assert(sizeof(struct p1_motion_sample)==32,"sample ABI");
_Static_assert(sizeof(struct p1_motion_rotation)==40,"rotation ABI");
_Static_assert(sizeof(struct p1_motion_ring)==13016,"ring ABI");

/* Revisions belong to a stream, timestamps to the shared SSC clock. A
 * disabled calibration is a barrier, not an invitation to apply an older
 * valid correction. A skipped revision can also hide such a barrier. */
static inline const struct p1_motion_cal *
p1_motion_at(const struct p1_motion_ring *r,unsigned sensor,uint64_t hub)
{
    if (!r || !hub || sensor<1 || sensor>2) return NULL;
    uint32_t revision=r->correction[sensor-1].revision;
    for (unsigned n=0;n<P1_MOTION_DEPTH && revision;n++,revision--) {
        const struct p1_motion_cal *c=&r->history[sensor-1][(revision-1)%P1_MOTION_DEPTH];
        if (c->revision!=revision || !c->hub) return NULL;
        if (c->hub<=hub) return c;
    }
    return NULL;
}
#endif
