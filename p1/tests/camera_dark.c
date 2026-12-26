/* Synthetic packed RAW10, real rear calibration and both production pixel paths. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdbool.h>
#include "camera_isp.c"
static unsigned seed=0x613d3e22u;
static unsigned step(void) {
    seed^=seed<<13;seed^=seed>>17;seed^=seed<<5;return seed;
}
static void fill(uint8_t *p, unsigned signal) {
    for(unsigned y=0;y<3000;y++)for(unsigned x=0;x<4000;x+=4){
        uint8_t *d=p+(size_t)y*5008+5*x/4;d[4]=0;
        for(unsigned i=0;i<4;i++){
            unsigned v=64+signal+__builtin_popcount(step()&0xffffu)-8;
            if(x>=1980 && x<2020)v=110;
            d[i]=v>>2;d[4]|=(v&3)<<(2*i);
        }
    }
}
static void test_ae(struct isp *isp,struct hakios_camera_frame f) {
    struct isp_stats st={.mean={.8,.55,.8},.bright=8,.cells=187500};
    struct hakios_camera_command cmd={0};
    isp->asked=false;isp->digital=1;isp->max_frame_lines=6112;isp->gain_min=288;
    assert(isp_ae(isp,&f,&st,&cmd)&&cmd.a==6064&&cmd.b==4096&&cmd.c==6112);
    for(int i=0;i<240;i++)assert(!isp_ae(isp,&f,&st,&cmd));
    assert(isp->digital==4);
    st.mean[1]=320;st.bright=880;
    for(int i=0;i<8;++i)if(isp_ae(isp,&f,&st,&cmd)) {
        assert(cmd.a<6064||cmd.b<4096);return;
    }
    assert(!"AE stuck after uncover");
}
int main(int argc,char **argv) {
    assert(argc==2);
    struct isp isp;isp_init(&isp);
    assert(isp_load_tuning(&isp,argv[1]));isp_tune(&isp,518,4754);
    isp.wb[0]=1.73f;isp.wb[2]=1.97f;isp.preview=true;
    struct hakios_camera_frame f={.sensor=1,.format=1,.black=64,.width=4000,.height=3000,.stride=5008,
        .frame_lines=6112,.gain=4096,.gain_max=4096,.gain_unity=256,.frame_lines_min=3064,
        .frame_lines_max=6112,.exposure_lines=6064,.margin=48};
    test_ae(&isp,f);
    isp.digital=4;
    struct isp_stats st;uint8_t *raw=calloc(3000,5008);
    assert(raw);fill(raw,0);
    unsigned cases=0;
    for (unsigned v=0;v<2;v++)for (unsigned order=0;order<4;order++){
        f.bayer=order;isp.turned=(order&1);isp_measure(&isp,&f,raw,&st);isp_dark_update(&isp,&f,&st);
        assert(isp.dark.strength>.75f && isp.dark.knee>=5 && isp.dark.knee<=9);
        unsigned w=v?1920:1504,h=v?1080:1128,s=w+64;
        size_t n=(size_t)s*h*3/2;
        uint8_t *a=malloc(n),*b=malloc(n);assert(a&&b);
        memset(a,0xab,n);memset(b,0xab,n);
        assert(isp_preview_lsc_prepare(&isp,&f,w,h)&&isp_preview_vector_ready(&isp));
        struct isp ref=isp;
        ref.preview_lsc=NULL;
        for (unsigned i=1;i<6;i++) {
            unsigned row=(h*i/6)&~1u;
            isp_render_nv12(&isp,&f,raw,a,s,a+h*s,s,w,h,row,row+2,v);
            isp_render_nv12(&ref,&f,raw,b,s,b+h*s,s,w,h,row,row+2,v);
        }
        assert(!memcmp(a,b,n));
        struct isp_shadow_sample q;
        assert(!isp_dark_sample(&isp,&f,raw,a,s,a+s*h,w-1,w,h,v,&q));
        assert(isp_dark_sample(&isp,&f,raw,a,s,a+s*h,s,w,h,v,&q));
        assert(q.pixels==10*w && q.y_sum[1]*4<q.y_sum[0] && q.chroma_abs[1]*4<q.chroma_abs[0]);
        assert(q.above[1]*4<q.above[0] && q.maximum[1]==q.maximum[0] && q.maximum[1]>128);
        printf("v=%u order=%u k=%.1f mix=%.3f y=%u/%u uv=%u/%u n=%u\n",
               v,order,isp.dark.knee,isp.dark.strength,q.y_sum[0],q.y_sum[1],q.chroma_abs[0],q.chroma_abs[1],q.pixels);
        isp_preview_lsc_release(&isp);free(a);free(b);cases++;
    }
    for (unsigned i=0;i<3;i++){
        struct hakios_camera_frame g=f;
        if(!i)g.sensor=2;else if(i==1)g.gain--;else g.black++;
        isp_dark_update(&isp,&g,&st);assert(isp.dark.strength==0);
    }
    fill(raw,26);isp_measure(&isp,&f,raw,&st);isp_dark_update(&isp,&f,&st);
    assert(isp.dark.strength==0 && shadow_scale(&isp.dark,0,0,0)==1);
    for(unsigned k=2;k<=9;k++)for(unsigned n=0;n<101;n++){
        struct isp_dark d={n/100.f,(float)k};float last=0;
        for(unsigned x=0;x<1024;x++){
            float scale=shadow_scale(&d,0,x,0);
            assert(scale>=last && scale<=1 && (x<2*k||scale==1));
            last=scale;
        }
    }
    free(raw);printf("%u paths, 240 repeated exposures and uncover passed\n",cases);
}
