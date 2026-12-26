/* RAM diagnostic only. Render two private 420v buffers from one actual
 * IMX586 input. Neither buffer goes into the graph or to a file. */
#include <sys/types.h>
#include <sys/sysctl.h>
void p1_preview_scalar_for_compare(struct isp *);
static void
p1_video_compare(const struct isp *isp,const struct hakios_camera_frame *f,
    const uint8_t *raw,uint64_t n)
{
    enum { W=1920,H=1080 };
    if (n>=360 || n%60!=30 || f->sensor!=1 || !isp->preview || isp->preview_lsc) return;
    int taken=-1;
    size_t len=sizeof(taken);
    if (sysctlbyname("kern.hakios.p1_ui_taken",&taken,&len,NULL,0) || len!=sizeof(taken) || taken) return;
    struct isp pair[2]={*isp,*isp};
    CVPixelBufferRef pb[2]={NULL,NULL};
    bool locked[2]={false,false};
    unsigned first=(unsigned)(n/60)&1, bad=0;
    double ms[2]={0,0};
    const char *why="prepare";
    for (unsigned i=0;i<2;i++) {
        if (!isp_preview_lsc_prepare(&pair[i],f,W,H) || !isp_preview_vector_ready(&pair[i])) goto out;
        if (!i) p1_preview_scalar_for_compare(&pair[i]);
        if (isp_preview_vector_ready(&pair[i])!=(i==1)) goto out;
        why="buffer";
        if (CVPixelBufferCreate(NULL,W,H,PF_420V,NULL,&pb[i])!=kCVReturnSuccess || !pb[i] ||
            CVPixelBufferGetPlaneCount(pb[i])!=2 || CVPixelBufferLockBaseAddress(pb[i],0)!=kCVReturnSuccess) goto out;
        locked[i]=true;
        for (unsigned p=0;p<2;p++) {
            size_t stride=CVPixelBufferGetBytesPerRowOfPlane(pb[i],p);
            unsigned rows=H>>p;
            uint8_t *base=CVPixelBufferGetBaseAddressOfPlane(pb[i],p);
            if (!base || stride<W || CVPixelBufferGetHeightOfPlane(pb[i],p)!=rows) goto out;
            for (unsigned y=0;y<rows;y++) memset(base+y*stride,i?0x55:0xaa,W);
        }
    }
    for (unsigned k=0;k<2;k++) {
        unsigned i=k^first;
        struct render_job j={&pair[i],f,raw,pb[i],PF_420V,W,H,8,false};
        uint64_t start=mach_absolute_time();
        dispatch_apply_f(j.pieces,dispatch_get_global_queue(QOS_CLASS_USER_INTERACTIVE,0),&j,render_piece);
        ms[i]=camera_interval_ms(start,mach_absolute_time());
    }
    for (unsigned p=0;p<2;p++) {
        const uint8_t *a=CVPixelBufferGetBaseAddressOfPlane(pb[0],p);
        const uint8_t *b=CVPixelBufferGetBaseAddressOfPlane(pb[1],p);
        size_t sa=CVPixelBufferGetBytesPerRowOfPlane(pb[0],p),sb=CVPixelBufferGetBytesPerRowOfPlane(pb[1],p);
        for (unsigned y=0;y<(H>>p);y++) if (memcmp(a+y*sa,b+y*sb,W)) bad++;
    }
    why=NULL;
    say("P1video: n=%llu seq=%llu first=%u size=1920x1080 pf=420v vector=1 bytes=%u bad_rows=%u scalar=%.3f neon=%.3f",
        (unsigned long long)n,(unsigned long long)f->sequence,first,W*H*3/2,bad,ms[0],ms[1]);
out:
    for (unsigned i=0;i<2;i++) {
        if (locked[i]) CVPixelBufferUnlockBaseAddress(pb[i],0);
        if (pb[i]) CVPixelBufferRelease(pb[i]);
        isp_preview_lsc_release(&pair[i]);
    }
    if (why) say("P1video: failed step=%s",why);
}
