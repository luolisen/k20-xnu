/* Exercise the shipped renderer and our exact extracted tables on a synthetic
 * RAW10 pattern. No camera data, screenshots or phone control in this test. */
#include "camera_isp.h"
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { W=640, H=480, N=W*H*3/2 };
static struct hakios_camera_frame frame={
    .width=4000, .height=3000, .stride=5008, .sensor=1, .format=1, .bayer=0, .black=64
};
static void pattern(uint8_t *raw) {
    for (unsigned y=0;y<frame.height;y++) {
        uint8_t *line=raw+(size_t)y*frame.stride;
        for (unsigned x=0;x<frame.width;x+=4) {
            unsigned value=(frame.sensor==2 ?
                x>=1036 && x<1556 && y>=776 && y<1164 :
                x>=1600 && x<2400 && y>=1200 && y<1800) ? 832 : 80;
            for (int i=0;i<4;i++) line[i]=(uint8_t)(value>>2);
            line[4]=0; line+=5;
        }
    }
}
static int test_crop(struct isp *isp, const uint8_t *raw, float z) {
    uint8_t *a=calloc(1,N), *b=calloc(1,N);
    assert(a && b);
    isp->preview=true; isp->zoom=z;
    isp_render_nv12(isp,&frame,raw,a,W,a+W*H,W,W,H,0,H,false);
    assert(isp_preview_lsc_prepare(isp,&frame,W,H));
    assert(!isp_preview_lsc_prepare(isp,&frame,W,H));
    for (int i=0;i<8;i++)
        isp_render_nv12(isp,&frame,raw,b,W,b+W*H,W,W,H,H*i/8,H*(i+1)/8,false);
    int width=0;
    for (int i=0;i<N;i++) assert(abs((int)a[i]-(int)b[i])<=1);
    for (int i=0;i<W;i++) if (b[H/2*W+i]>190) width++;
    assert(b[H/2*W+W/2]>190 && b[H/2*W+5]<155);
    isp_preview_lsc_release(isp); isp_preview_lsc_release(isp);
    assert(!isp->preview_lsc);
    free(a); free(b);
    return width;
}
int main(int argc,char **argv) {
    assert(argc>=3);
    struct isp isp; isp_init(&isp);
    assert(isp_load_tuning(&isp,argv[1]));
    for (int i=2;i<argc;i++) {
        assert(!isp_load_tuning(&isp,argv[i]) && !isp.tuning);
        assert(isp_load_tuning(&isp,argv[1]));
    }
    int front=isp.tuning->ccm.lights==4;
    if (front) frame=(struct hakios_camera_frame){
        .width=2592, .height=1940, .stride=3248, .sensor=2, .format=1, .bayer=1, .black=64
    };
    assert(isp.tuning->refs==10 && isp.tuning->ccm.lights==(front?4u:3u) &&
           isp.tuning->lsc.lights==isp.tuning->ccm.lights);
    /* In particular, project every turn on Sunny's non-monotone B/G line. */
    for (unsigned j=0;j<isp.tuning->refs;j++) {
        const float *ref=isp.tuning->ref[j];
        isp.wb[0]=1/ref[0]; isp.wb[2]=1/ref[1];
        assert(fabsf(isp_cct(&isp)-ref[2])<.02f);
    }
    isp.wb[0]=isp.wb[2]=1;
    uint8_t *raw=calloc(frame.height,frame.stride); assert(raw);
    pattern(raw);
    /* This rectangle is aligned to 8x8 sensor pixels. Its 100x75 block
     * perimeter has 350 edges. Verify the actual sum, including high bits. */
    int64_t peak=-1;
    float level,previous;
    const float focus=isp_focus_measure(&frame,raw,0,0,1,1,&level,&peak);
    assert(focus==isp_sharpness(&frame,raw,0,0,1,1,&previous) && level==previous);
    if (front) assert(peak>0);
    else assert(peak==INT64_C(350)*(832-80)*(832-80)*32*32);
    assert(isp_focus_measure(&frame,raw,.46f,.47f,.54f,.53f,&level,&peak)==0 && peak==0);
    for (int lux=0;lux<=600;lux+=30) for (int cct=1800;cct<=9200;cct+=200) {
        isp_tune(&isp,lux,cct);
        assert(isp.lsc.on);
        for (int i=0;i<3;i++) {
            const float *m=isp.ccm[i];
            assert(fabsf(m[0]+m[1]+m[2]-1)<(front && i==2?.012f:.001f));
            for (int y=0;y<LSC_H;y++) for (int x=0;x<LSC_W;x++) {
                float g=isp.lsc.gain[i][y][x]; assert(g>=.5f && g<=8.f);
            }
        }
    }
    isp_tune(&isp,270,5100);
    struct isp_stats stats;
    isp_measure(&isp,&frame,raw,&stats); assert(stats.cells>0);
    for (int j=0;j<3;j++) assert(isfinite(stats.mean[j]) && stats.mean[j]>0);
    int a=test_crop(&isp,raw,1), b=test_crop(&isp,raw,2);
    assert(abs(a-128)<=1 && abs(b-256)<=(front?2:1));
    isp_awb(&isp,&stats);
    for (int j=0;j<3;j++) assert(isfinite(isp.wb[j]) && isp.wb[j]>0);
    assert(isfinite(isp_cct(&isp)) && isp_cct(&isp)>0);
    isp_release_tuning(&isp); isp_release_tuning(&isp);
    assert(!isp.tuning);
    free(raw);
    printf("PASS ISP synthetic RAW10 crop widths: %d %d sensor=%u\n",a,b,frame.sensor);
    return 0;
}
