/* Sparse RAW10 input covers exactly the cells used by the production meter.
 * The table is decoded from this phone's vendor package, not re-created. */
#include <assert.h>
#include <stdio.h>
#include "camera_isp.c"
static void pair(uint8_t *p,unsigned a,unsigned b) {
    a+=64;b+=64;assert(a<=1023 && b<=1023);
    p[0]=a>>2;p[1]=b>>2;p[4]=(a&3)|((b&3)<<2);
}
static void paint(uint8_t *raw,unsigned hot,unsigned red,unsigned mean) {
    unsigned i=0;
    for(unsigned y=0;y<1940;y+=8) for(unsigned x=0;x<2592;x+=8) {
        uint8_t *p=raw+y*3248+x*5/4;
        pair(p,mean,i++<hot?red:mean/2);
        pair(p+3248,mean/2,mean);
    }
}
int main(int argc,char **argv) {
    assert(argc==2);
    struct hakios_camera_frame f={.sensor=2,.format=1,.black=64,.bayer=1,
        .width=2592,.height=1940,.stride=3248,.frame_lines=2064,.gain=256,
        .gain_max=4096,.gain_unity=256,.frame_lines_min=2064,.frame_lines_max=4128,
        .exposure_lines=1000,.margin=16};
    struct isp s;isp_init(&s);s.wb[0]=s.wb[2]=2;
    uint8_t *raw=calloc(1940,3248);assert(raw);
    struct isp_stats st,ref;struct hakios_camera_command cmd={0};
    paint(raw,2000,870,144);
    isp_measure(&s,&f,raw,&st);assert(st.front_peak==0 && !st.front_clipped);
    s.lsc.on=true;
    for(unsigned k=0;k<3;k++) for(unsigned y=0;y<LSC_H;y++)
        for(unsigned x=0;x<LSC_W;x++)s.lsc.gain[k][y][x]=1;
    isp_measure(&s,&f,raw,&st);assert(st.cells==78732 && st.bright==152);
    assert(st.front_peak==1736 && st.front_clipped==2000 && st.grey_cells==st.cells-2000);
    assert(isp_ae(&s,&f,&st,&cmd) && cmd.a<700 && cmd.a>500);
    assert(!isp_ae(&s,&f,&st,&cmd)); /* previously requested exposure not yet observed */
    s.asked=false;
    struct hakios_camera_frame rear=f;rear.sensor=1;
    isp_measure(&s,&rear,raw,&ref);assert(ref.front_peak==0 && !ref.front_clipped);
    assert(!memcmp(st.hist,ref.hist,sizeof(st.hist)) && !memcmp(st.neutral,ref.neutral,sizeof(st.neutral)));
    assert(!isp_ae(&s,&rear,&st,&cmd)); /* even stale front statistics cannot move rear AE */
    paint(raw,0,950,144);isp_measure(&s,&f,raw,&st);assert(st.front_peak==152);
    assert(!isp_ae(&s,&f,&st,&cmd));
    paint(raw,787,950,144);isp_measure(&s,&f,raw,&st);
    assert(st.front_clipped==787 && st.front_peak==152 && !isp_ae(&s,&f,&st,&cmd));
    paint(raw,788,950,144);isp_measure(&s,&f,raw,&st);
    assert(st.front_clipped==788 && st.front_peak>1800 && isp_ae(&s,&f,&st,&cmd));
    s.asked=false;
    assert(isp_load_tuning(&s,argv[1]));isp_tune(&s,280,4750);assert(s.lsc.on);
    paint(raw,4500,860,144);isp_measure(&s,&f,raw,&st);
    assert(st.front_clipped>=4500 && st.front_peak>WHITE && isp_ae(&s,&f,&st,&cmd));
    printf("S5K3T2 peak=%.0f clipped=%u/%u lines=%u\n",st.front_peak,st.front_clipped,st.cells,cmd.a);
    s.asked=false;paint(raw,0,0,1);isp_measure(&s,&f,raw,&st);
    assert(!st.front_clipped && isp_ae(&s,&f,&st,&cmd) && cmd.a>1000);
    f.gain=f.gain_max;f.exposure_lines=4112;f.frame_lines=4128;
    s.asked=false;assert(isp_ae(&s,&f,&st,&cmd)&&cmd.c==4128&&cmd.a==4112&&cmd.b==4096);
    for(unsigned i=0;i<200;i++)assert(!isp_ae(&s,&f,&st,&cmd));
    assert(s.digital==4);
    paint(raw,0,0,300);isp_measure(&s,&f,raw,&st);
    assert(st.front_clipped==st.cells);
    for(unsigned i=0;i<8;i++)if(isp_ae(&s,&f,&st,&cmd))break;
    assert(cmd.a<4112 || cmd.b<4096);
    free(raw);isp_release_tuning(&s);
    puts("front highlights, thresholds, controls, rear isolation passed");
}
