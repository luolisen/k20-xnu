/* Frame storage lives until the next call or close. No pixel ownership is
 * transferred. All calls for one encoder must be serialized. */
#ifndef P1_CAMERA_AVC_H
#define P1_CAMERA_AVC_H
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#ifdef __cplusplus
extern "C" {
#endif
struct p1_avc;
struct p1_access_unit {
    const uint8_t *data,*sps,*pps;
    size_t size,sps_size,pps_size;
    bool sync;
};
struct p1_avc *p1_avc_open(int width,int height,int fps,int bitrate,int interval,int threads,bool full);
bool p1_avc_encode(struct p1_avc *,const uint8_t *y,size_t stride_y,const uint8_t *uv,size_t stride_uv,
                   int64_t timestamp_ms,bool idr,struct p1_access_unit *out);
void p1_avc_close(struct p1_avc *);
#ifdef __cplusplus
}
#endif
#endif
