/* The production AF code is included by the harness. No hardware operations. */
static uint32_t rnd=0xa1102f17;
static unsigned noise(void) {
    rnd^=rnd<<13;rnd^=rnd>>17;rnd^=rnd<<5;
    return __builtin_popcount(rnd&0xffffu);
}
static float win[4]={.4f,.4f,.6f,.6f};
static uint8_t *raw;
static struct hakios_camera_frame f={
    .width=4000,.height=3000,.stride=5008,.sensor=1,.format=1,.bayer=0,.black=64,
    .gain_unity=256,.gain=4096,.gain_max=4096,.focus=180,
    .reserved={HAKIOS_CAMERA_FOCUS_RANGE_MAGIC,180,579}
};
static void pattern(unsigned depth,unsigned bias) {
    for(unsigned y=1184;y<1816;y++)for(unsigned x=1584;x<2416;x+=4){
        uint8_t *b=raw+(size_t)f.stride*y+5*x/4;b[4]=0;
        for(unsigned k=0;k<4;k++) {
            unsigned v=64+bias+noise()-8+((((x+k)/24)^(y/24))&1 ? depth : 0);
            assert(v<1024);
            b[k]=v>>2;b[4]|=(v&3)<<(k*2);
        }
    }
}
static void exposure(struct af *a, bool locked) {
    f.sequence++; f.time+=66666667;
    af_frame(1,a,&f,raw,win,locked);
}
int main(void){
    raw=calloc(f.height,f.stride);assert(raw);
    for(unsigned b=0;b<4;b++){
        f.bayer=b;
        float l,coh;int64_t peak;
        pattern(0,0);
        float original=isp_focus_measure(&f,raw,.4,.4,.6,.6,&l,&peak);
        int64_t check_peak;
        float corrected=isp_focus_structure(&f,raw,.4,.4,.6,.6,&l,&check_peak,&coh);
        assert(peak==check_peak && peak>0 && original>0 && corrected<original*.08f && coh<.07f);
        struct af af={.now=true,.state=AF_STEADY,.sweep=true};
        moves=0;f.focus=180;position=180;
        for(unsigned i=0;i<30;i++){
            if(i==8){af_new_window(&af);af.now=true;af.state=AF_STEADY;af.sweep=true;}
            exposure(&af,false);
            assert(af.obscured && !af.now && !moves && !af.sharpness && af.at==180 && af.state==AF_WATCH);
        }
        pattern(5,0); /* Low-light edges at only five 10-bit counts of contrast. */
        float visible=isp_focus_structure(&f,raw,.4,.4,.6,.6,&l,&peak,&coh);
        assert(visible>corrected && coh>.25f && l<4.5f);
        for(unsigned k=0;k<4;k++)exposure(&af,true);
        assert(af.obscured && !moves);
        exposure(&af,false);assert(af.obscured && !moves);
        exposure(&af,false);assert(!af.obscured && af.now && !moves);
        exposure(&af,false);assert(moves==1 && af.state==AF_SWEEP);
        /* Simulate loss of contrast while the next confirmed exposure is pending. */
        exposure(&af,false);assert(af.queued_dac==228 && moves==2);
        pattern(0,0);exposure(&af,false);
        assert(af.obscured && af.at==228 && !af.queued_dac && moves==2 && f.focus!=af.at);
        f.focus=228;exposure(&af,false);assert(af.obscured && f.focus==af.at && moves==2);
        struct isp isp={.dark={.strength=1.f,.knee=7.f}};
        isp_dark_preserve(&isp,coh);assert(!isp.dark.strength);
        struct isp_stats s={.mean={2.01,1.6,1.4},.cells=2000,.green_delta={0,50,20,300}};
        isp_dark_update(&isp,&f,&s);assert(!isp.dark.strength);
        s.mean[0]=1.64;
        isp_dark_update(&isp,&f,&s);assert(isp.dark.strength<.50f && isp.dark.strength>.40f);
        printf("bayer=%u raw_variance=%.5f corrected=%.5f dim_texture=%.5f coherence=%.5f\n",
            b,original,corrected,visible,coh);
    }
    /* The 138th run had a 0.312569 score after a 1.917218 peak.
     * Recheck once, reject a second mismatch and never overwrite the last
     * supported lens position. A stale coarse peak must not win fine AF. */
    struct af a={.bounded_driver_ramp=true,.state=AF_SETTLE,.at=435,.best=435,
                 .target=435,.minimum=180,.maximum=579,.best_sharpness=1.917218f,.best_level=150.544f};
    assert(!af_landing_valid(&a,.312569f,150.544f));
    assert(!af_landing_valid(&a,1.917218f,60.f));
    assert(af_landing_valid(&a,1.8f,146.f));
    raphael_saved_focus=519;f.focus=435;f.gain=1024;
    pattern(40,110);moves=0;exposure(&a,false);
    assert(a.rechecked && a.state==AF_FINE_SEARCH && a.best_sharpness<0 && a.at==423 && a.fine_to==447);
    unsigned tries=0;
    while(a.state==AF_FINE_SEARCH && tries++<5){f.focus=position;exposure(&a,false);}
    assert(a.state==AF_SETTLE && a.best_sharpness>0 && a.best_sharpness<1.0f && moves==4);
    pattern(80,10);f.focus=position;exposure(&a,false);
    assert(a.state==AF_WATCH && a.sharpness==0 && moves==4 && raphael_saved_focus==519);
    for(unsigned target=180;target<=579;target++) {
        struct af grid={.minimum=180,.maximum=579,.bounded_driver_ramp=true,.best=target,.best_sharpness=1000};
        af_fine_begin(1,&grid,2);
        assert(grid.at>=180 && grid.at<=target && grid.fine_to<=579 && grid.fine_to>=target &&
               (target-grid.at)%AF_FINE==0 && grid.best_sharpness<0);
    }
    struct isp_shadow_history prev={0};struct isp_shadow_sample q={.pixels=15040};
    unsigned two,three;
    q.above_mask[0]=7;
    q.above_mask[234]=UINT64_C(1)<<63;
    assert(!isp_dark_repeat(&prev,&q,1,1504,1128,false,false,1,&two,&three)&&!two&&!three);
    q.above_mask[0]=14;
    assert(isp_dark_repeat(&prev,&q,31,1504,1128,false,false,1,&two,&three)&&two==3&&!three);
    q.above_mask[0]=12;
    assert(isp_dark_repeat(&prev,&q,61,1504,1128,false,false,1,&two,&three)&&two==3&&three==2);
    assert(!isp_dark_repeat(&prev,&q,91,1504,1128,false,false,2,&two,&three)&&!two&&!three);
    assert(!isp_dark_repeat(&prev,&q,126,1504,1128,false,false,2,&two,&three)&&!two&&!three);
    assert(!isp_dark_repeat(&prev,&q,145,1504,1128,true,false,2,&two,&three));
    assert(!isp_dark_repeat(&prev,&q,144,1504,1128,true,false,2,&two,&three));
    assert(!isp_dark_repeat(&prev,&q,147,1600,1128,true,false,2,&two,&three));
    assert(!prev.seq); free(raw);
    puts("paired green, cover, lock, tap, epoch, dim structure and repeat-mask checks passed");
}
