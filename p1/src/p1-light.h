/* Only the latest on-change state, plus a stream heartbeat. Keep ADC,
 * calibration and motion samples in the sensor service. */
#ifndef P1_LIGHT_H
#define P1_LIGHT_H
#define P1_LIGHT_CTL "kern.p1_light"
#define P1_LIGHT_VERSION 1u
struct p1_light_sample {
    uint64_t heartbeat,light_time,proximity_time;
    uint32_t version,sequence,lux_bits,nearby,light_quality,proximity_quality;
};
_Static_assert(sizeof(struct p1_light_sample)==48,"light ABI");
#endif
