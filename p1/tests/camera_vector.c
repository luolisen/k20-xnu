/* Compare the actual two render paths using synthetic RAW10, including
 * uncached/non-vector sizes, pitched planes, reversal and four CFA orders. */
#include <assert.h>
#include <time.h>
#include <stdio.h>
#include <stdbool.h>
#include <stdint.h>
#include "camera_isp.c"

static uint32_t seed=0xa326e839u;
static uint32_t rnd(void) {
    seed^=seed<<13;seed^=seed>>17;seed^=seed<<5;return seed;
}
static double now(void){
    struct timespec x;
    clock_gettime(CLOCK_MONOTONIC_RAW,&x);
    return x.tv_sec*1e3+x.tv_nsec/1e6;
}
#ifdef P1_VIDEO_NEON
enum { W=1920,H=1080,S=1984,N=S*H*3/2 };
static const float identity_zoom=2000.0f/1920.0f;
#else
enum { W=1504,H=1128,S=1536,N=S*H*3/2 };
static const float identity_zoom=1.329f;
#endif
static void run(const struct isp *isp,struct hakios_camera_frame *f,const uint8_t *raw,uint8_t *out,bool video,
                unsigned first,unsigned end) {
    isp_render_nv12(isp,f,raw,out,S,out+H*S,S,W,H,first,end,video);
}
static void fallback(struct isp *isp,struct hakios_camera_frame f){
    for(int i=0;i<7;i++){
        struct hakios_camera_frame v=f;unsigned w=W,h=H;
        isp->zoom=1.0f;
        switch(i){
        case 0:v.sensor=3-v.sensor;break;
        case 1:v.stride-=8;break;
        case 2:v.width-=4;break;
        case 3:v.height-=2;break;
        case 4:v.bayer=4;break;
        case 5:w-=2;break;
        case 6:h-=2;break;
        }
        bool ok=isp_preview_lsc_prepare(isp,&v,w,h);
        bool eligible=v.sensor==1 || p1_front_raw(&v);
        assert(ok==eligible && !isp_preview_vector_ready(isp));
        isp_preview_lsc_release(isp);
    }
}
int main(int argc,char **argv){
    assert(argc==3);
    struct isp isp;isp_init(&isp);
    struct hakios_camera_frame f={.width=4000,.height=3000,.stride=5008,.sensor=1,.format=1,.black=64};
#ifdef P1_TEST_FRONT
    f=(struct hakios_camera_frame){.width=2592,.height=1940,.stride=3248,.sensor=2,.format=1,.black=64};
#endif
    uint8_t *raw=malloc(f.height*f.stride), *a=malloc(N),*b=malloc(N);
    assert(raw && a && b && isp_load_tuning(&isp,argv[1]));
    for(size_t i=0;i<(size_t)f.height*f.stride;i++)raw[i]=(uint8_t)rnd();
    const float z[]={1.0f,1.01f,identity_zoom,1.5f,2.5695f,4.0f,8.0f,16.0f};
#ifdef P1_VIDEO_NEON
    assert(p1_vector_size(1920,1080));
#else
    assert(!p1_vector_size(1920,1080));
#endif
    assert(p1_vector_size(1504,1128));
    assert(!p1_vector_size(1920,1128) && !p1_vector_size(1504,1080));
    unsigned pairs=0, accelerated=0, full=0;bool bench=atoi(argv[2])==1;
    double a_ms=0,b_ms=0;
    for(unsigned k=0;k<128;k++){
        isp.turned=(k/4)&1;isp.preview=1;isp.zoom=z[k/16];
        f.bayer=k%4;
        isp_tune(&isp,120+(k*73)%410,2200+(k*431)%5900);
        isp.wb[0]=1.03f+(k%12)*.13f;isp.wb[2]=1.32f+(k%9)*.06f;isp.digital=k%3?1.0f:2.4f;
        assert(isp.lsc.on && isp_preview_lsc_prepare(&isp,&f,W,H));
        struct p1_gather *g=isp.preview_lsc->gather;
        bool enabled=isp_preview_vector_ready(&isp);
        assert(enabled==(g!=NULL));
        uint32_t x0,y0,cw,ch;crop(&isp,&f,W,H,&x0,&y0,&cw,&ch);
        assert(enabled==(cw!=W || ch!=H));
        if (enabled) {
            accelerated++;
            for(unsigned j=0;j<W/4;j++){
                assert(g[j].start<=f.width/4*5-32);
                for(unsigned w=0;w<2;w++)for(unsigned m=0;m<16;m++){
                    assert(g[j].msb[w][m]<64 && g[j].lsb[w][m]<64);
                    assert(g[j].shift[w][m]>=-6 && g[j].shift[w][m]<=0);
                }
            }
        }
        memset(a,0xaf,N);memset(b,0xaf,N);
        const bool all=bench || (k%16==1 || k%16==14);
        if(all)full++;
        unsigned slices=all?1:3;
        for (unsigned j=0;j<slices;j++){
            unsigned start=all?0:(j==0?0:j==1?(rnd()%(H-8))&~1u:H-8);
            unsigned end=all?H:start+8;
            for(int side=0;side<2;side++){
                bool fast=side^(k&1);
                isp.preview_lsc->gather=fast?g:NULL;
                double t=now();
                run(&isp,&f,raw,fast?b:a,(k/8)&1,start,end);
                double dt=now()-t;
                if(fast)b_ms+=dt;else a_ms+=dt;
            }
            pairs+=(end-start)/2;
        }
        isp.preview_lsc->gather=g;
        /* Compare every sample and untouched padding, including horizontal reversal. */
        if(memcmp(a,b,N)){
            for(size_t i=0;i<N;i++)if(a[i]!=b[i]){
                fprintf(stderr,"mismatch k=%u offset=%zu old=%u new=%u\n",k,i,a[i],b[i]);break;
            }
            return 1;
        }
        isp_preview_lsc_release(&isp);isp_preview_lsc_release(&isp);
        assert(!isp_preview_vector_ready(&isp));
    }
    fallback(&isp,f);
    assert(accelerated==(f.sensor==2?128u:112u));
    printf("exact=128 accelerated=%u full=%u row_pairs=%u scalar_ms=%.3f candidate_ms=%.3f\n",
           accelerated,full,pairs,a_ms,b_ms);
    isp_release_tuning(&isp);free(raw);free(a);free(b);
    return 0;
}
