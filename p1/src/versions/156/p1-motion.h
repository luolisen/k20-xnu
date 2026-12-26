/* ABI of the Raphael RAM-only motion service. Factory-adjusted physical
 * samples already use Android device axes. No calibration reset or write. */
#ifndef P1_MOTION_H
#define P1_MOTION_H
#define P1_MOTION_VERSION 1u
#define P1_MOTION_DEPTH 32u
#define P1_MOTION_SOURCES 5u
#define P1_MOTION_TICKS 1400u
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
struct p1_motion_ring {
    uint32_t version,online;
    uint32_t written[P1_MOTION_SOURCES],batches[P1_MOTION_SOURCES];
    struct p1_motion_cal correction[2]; /* gyroscope, magnetic field */
    struct p1_motion_sample values[P1_MOTION_SOURCES][P1_MOTION_DEPTH];
};
_Static_assert(sizeof(struct p1_motion_cal)==80,"calibration ABI");
_Static_assert(sizeof(struct p1_motion_sample)==32,"sample ABI");
_Static_assert(sizeof(struct p1_motion_ring)==5328,"ring ABI");
#endif
