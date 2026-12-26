/* Both endpoints share Apps SMMU v2, the AOP mailbox and the physical SMEM
 * device. Only these ownership checks and the lifecycle calls cross edges. */
#ifndef P1_DSP_PAIR_H
#define P1_DSP_PAIR_H
#include "p1-srpc-layout.h"
#define P1_AUDIO_SID 0x1b21u
static inline bool
p1_dsp_disjoint(uint32_t a,uint32_t an,uint32_t b,uint32_t bn,uint32_t limit)
{
    if (!an || !bn || a>=limit || b>=limit || an>limit-a || bn>limit-b) return false;
    return a+an<=b || b+bn<=a;
}
static inline bool
p1_dsp_audio_route(uint32_t slot,uint32_t cb,uint32_t smr,uint32_t s2cr)
{
    return slot<256 && cb<256 && smr==(0x80000000u|P1_AUDIO_SID) &&
           (s2cr&0x300ffu)==cb;
}
static inline bool
p1_dsp_distinct(uint32_t slot,uint32_t cb,uint32_t sensor_slot,uint32_t sensor_cb)
{
    return slot<256 && cb<256 && sensor_slot<256 && sensor_cb<256 &&
           sensor_slot!=slot && sensor_cb!=cb && P1_AUDIO_SID!=P1_SRPC_SID;
}
#ifdef KERNEL
bool p1_sensor_configure(uint32_t mode);
void p1_sensor_audio_ready(bool mapped,uint32_t slot,uint32_t cb);
void p1_sensor_stop_edge(bool emergency);
#endif
#endif
