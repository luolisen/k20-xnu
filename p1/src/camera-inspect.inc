#include "camera-af-observe.inc"
/* RAM camgesture only. Verify real PrimaryScaler luma before unlocking the
 * CVPixelBuffer. Re-render selected RAW rows uncached, then again at 1x.
 * Only counters and dimensions leave the process. No pixels or row hashes. */
static void
p1_camera_inspect(const struct isp *live,const struct hakios_camera_frame *f,
                  const uint8_t *raw,CVPixelBufferRef pb,unsigned w,unsigned h,bool video)
{
    pthread_once(&p1_af_once,p1_af_observe);
    if (w!=1504 || h!=1128 || f->sensor!=1 || f->width!=4000 || f->height!=3000 ||
        !live->preview || !live->lsc.on || !isfinite(live->zoom) || live->zoom<1 ||
        live->zoom>MAX_ZOOM || CVPixelBufferGetPlaneCount(pb)!=2) return;
    const uint8_t *actual=CVPixelBufferGetBaseAddressOfPlane(pb,0);
    size_t stride=CVPixelBufferGetBytesPerRowOfPlane(pb,0);
    if (!actual || stride<w) return;
#ifdef P1_PREVIEW_NEON
    const uint8_t *uv=CVPixelBufferGetBaseAddressOfPlane(pb,1);
    size_t pitch=CVPixelBufferGetBytesPerRowOfPlane(pb,1);
    if (!uv || pitch<w || CVPixelBufferGetHeightOfPlane(pb,1)<h/2) return;
    unsigned luma_diff=0,uv_diff=0,uv_wrong=0,uv_samples=0;
#endif
    /* Single output pair only. Both planes have valid full-size offsets;
     * calloc commits physical pages for the three pairs actually touched. */
    uint8_t *tmp=calloc(1,(size_t)w*h*3/2);
    if (!tmp) return;
    struct isp ref=*live;
    ref.preview_lsc=NULL;
    unsigned wrong=0,changed=0,samples=0;
    for (unsigned i=1;i<4;i++) {
        unsigned y=(h*i/4)&~1u;
        for (unsigned src=0;src<2;src++) {
            ref.zoom=src ? 1.f : live->zoom;
            isp_render_nv12(&ref,f,raw,tmp,w,tmp+(size_t)w*h,w,w,h,y,y+2,video);
            for (unsigned row=y;row<y+2;row++) for (unsigned x=0;x<w;x++) {
                int diff=abs((int)actual[(size_t)row*stride+x]-tmp[(size_t)row*w+x]);
#ifdef P1_PREVIEW_NEON
                if (!src) luma_diff+=diff!=0;
#endif
                if (src) changed+=diff>1;
                else {wrong+=diff>1; samples++;}
            }
#ifdef P1_PREVIEW_NEON
            if (!src) for (unsigned x=0;x<w;x++) {
                int diff=abs((int)uv[(size_t)(y/2)*pitch+x]-tmp[(size_t)w*(h+y/2)+x]);
                uv_diff+=diff!=0; uv_wrong+=diff>1; uv_samples++;
            }
#endif
        }
    }
    free(tmp);
    say("P1 crop probe: seq=%llu zoom=%.4f output=%ux%u samples=%u disagree=%u different_from_1x=%u",
        (unsigned long long)f->sequence,live->zoom,w,h,samples,wrong,changed);
#ifdef P1_PREVIEW_NEON
    say("P1 NV12: seq=%llu y=%u y_diff=%u uv=%u uv_diff=%u uv_gt1=%u",
        (unsigned long long)f->sequence,samples,luma_diff,uv_samples,uv_diff,uv_wrong);
#endif
}
