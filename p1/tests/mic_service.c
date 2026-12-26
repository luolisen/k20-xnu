#define P1_PCM_TEST 1
#define main test_slim_base
#include "slim.c"
#undef main
#include "p1-mic-ring.h"
#include "p1-tone.h"
static void ring_test(void){
    static struct p1_mic_queue q;
    int16_t data[1920],out[512];
    for(unsigned i=0;i<960;i++){data[2*i]=(int16_t)i;data[2*i+1]=-132;}
    assert(!p1_mic_push(&q,1,data,960));q.epoch=17;q.reader=5;
    assert(!p1_mic_push(&q,16,data,960) && !p1_mic_push(&q,17,data,961));
    for(unsigned n=0;n<360;n++){
        assert(p1_mic_push(&q,17,data,960));
        if(!n){assert(!p1_mic_pop(&q,5,17,out,512));continue;}
        assert(!p1_mic_pop(&q,6,17,out,512) && !p1_mic_pop(&q,5,18,out,512));
        assert(p1_mic_pop(&q,5,17,out,512)==512);
        for(int i=0;i<512;i++)assert(out[i]==i);
        assert(p1_mic_pop(&q,5,17,out,448)==448);
        for(int i=0;i<448;i++)assert(out[i]==i+512);
    }
    assert(q.consumed==359*960 && !q.dropped);
    for(unsigned i=0;i<30;i++)assert(p1_mic_push(&q,17,data,960));
    assert(p1_mic_pop(&q,5,17,out,512)==512 && q.dropped==29*960);
    assert(p1_mic_pop(&q,5,17,out,512)==512);
    assert(p1_mic_pop(&q,5,17,out,512)==512);
    assert(p1_mic_pop(&q,5,17,out,512)==384 && q.short_reads==1 && !q.primed);
    p1_mic_clear(&q);
    for(unsigned i=0;i<sizeof q;i++)assert(!((const uint8_t *)&q)[i]);
    q.epoch=18;q.reader=5;
    assert(!p1_mic_push(&q,17,data,960) && !p1_mic_pop(&q,5,18,out,512));
}
static void tones(void){
    for(unsigned pass=1;pass<=2;pass++){
        struct p1_meter m;p1_meter_init(&m);
        for(unsigned i=0;i<24*P1_BIN;i++){
            int16_t x=p1_tone_sample(i,pass);
            assert(x>=-650 && x<=650);
            p1_meter_push(&m,&x,1);
        }
        assert(m.count==24);
        for(unsigned k=1;k<23;k++){
            unsigned a=pass==1?m.bins[k].low:m.bins[k].high,b=pass==2?m.bins[k].low:m.bins[k].high;
            if(k<8)assert(a>649000 && a<651000 && b<100);
            if(k>8 && k<15)assert(!a && !b && !m.bins[k].peak);
            if(k>15)assert(b>649000 && b<651000 && a<100);
        }
    }
}
struct finish_check {uint64_t due;unsigned calls;bool reject;};
static bool timed_finish(void *arg) {
    struct finish_check *c=arg;
    assert(!c->calls && elapsed>=c->due && handler && p1_pcm.active && mock_reader==p1_pcm_session);
    ++c->calls;
    sleep_us(2200);
    return !c->reject;
}
static void deadlines(void){
    reset();
    for(unsigned bad=0;bad<2;++bad)for(unsigned periods=1;periods<=22;++periods){
        memset(&fake,0,sizeof(fake));memset(&p1_pcm,0,sizeof(p1_pcm));
        memset(trace,0,sizeof(trace));fake.base=p1_pcm_serial;
        p1_pcm_session=mock_reader=periods+100+bad*22;
        mock_frames=0;mock_until=960*periods;
        struct finish_check c={.due=elapsed+235000,.reject=bad};
        assert(p1_pcm_afe_start());
        bool ok=p1_pcm_capture(c.due,timed_finish,&c);
        assert(!!c.calls==(periods>=12) && ok==(!bad || !c.calls));
        if(c.calls) {
            assert(p1_pcm.early_periods==11 && p1_pcm.early_changes==11 &&
                p1_pcm.early_peak==32768 && p1_pcm.early_nonzero==11*960);
            assert(p1_pcm.first_us<c.due && p1_pcm.hpf_due_us==c.due);
            if(bad)assert(!p1_pcm.hpf_done_us && p1_pcm.consumed==11);
            else assert(p1_pcm.hpf_done_us==c.due+2200);
        } else assert(!p1_pcm.hpf_due_us && !p1_pcm.hpf_done_us);
        assert(p1_pcm_end() && !handler && !p1_pcm.allocated);
        unsigned calls=c.calls;sleep_ms(500);assert(calls==c.calls);
    }
    puts("44 timed callbacks, short stops and failures passed");
}
int main(void){
    ring_test();tones();
    reset();mock_reader=0;
    uint32_t previous=0;
    for(unsigned k=1;k<=20;k++){
        memset(&p1_pcm,0,sizeof(p1_pcm));memset(&fake,0,sizeof(fake));
        p1_pcm_session=mock_reader=k;fake.base=p1_pcm_serial;
        mock_frames=0;mock_until=960*(k==1?1150:k);
        assert(p1_pcm_wanted() && p1_pcm_afe_start() && p1_pcm_capture(0,NULL,NULL));
        assert(mock_frames==mock_until && p1_pcm.consumed==mock_until/960);
        assert(p1_pcm.sent==p1_pcm.consumed+8 && !p1_pcm.fault);
        if(previous)assert(p1_pcm_event(7,0x201,0x10d9a,previous,NULL,0) && !p1_pcm.fault);
        previous=p1_pcm.token_base;
        assert(!p1_pcm_wanted() && p1_pcm_end() && !p1_pcm.active && !handler && !p1_pcm.allocated);
        assert(fake.put==1 && p1_pcm_serial>fake.base && !(p1_pcm_serial&7));
        memset(trace,0,sizeof(trace));
    }
    p1_pcm_after_shutdown();
    deadlines();
    puts("mono queue, stale reads, bounded backlog, two calibrated tone orders and 20 capture lifetimes passed");
}
