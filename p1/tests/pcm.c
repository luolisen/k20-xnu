#define P1_PCM_TEST 1
#define main test_all_slim
#include "slim.c"
#undef main
static void run(unsigned fail,unsigned reject,unsigned timeout,unsigned corrupt) {
    reset();memset(&p1_pcm,0,sizeof p1_pcm);memset(&fake,0,sizeof fake);
    memset(pcm_pages,0xda,sizeof pcm_pages);
    fake.fail=fail;fake.reject=reject;fake.timeout=timeout;fake.corrupt=corrupt;
    assert(!p1_pcm_event(7,0x201,0x10d9a,2,NULL,0));
    assert(!p1_pcm_event(8,0,0x10d9a,0x40000000,NULL,0));
    bool ok=p1_pcm_afe_start() && p1_pcm_capture(0,NULL,NULL);
    bool released=p1_pcm_end();
    if(!fail && !reject && !timeout && !corrupt)puts(trace);
    assert(!handler && !p1_pcm.active && !p1_pcm_afe_start());
    assert(elapsed<5100000);
    if(!reject && !timeout && !corrupt){
        assert(ok==(fail==0 || fail==7 || fail==8));assert(released);
        if(ok){
            assert(fake.cmd==12 && fake.post==150 && fake.done==150 && p1_pcm.frames==144000);
            assert(p1_pcm.layout==(fail==8?2u:1u));
            assert(p1_pcm.varying[0]==(fail==7?0u:150u));
            assert(p1_pcm.peak[0]==(fail==7?0u:32768u) && p1_pcm.peak[1]==(fail==7?0u:456u));
            assert(fake.cleans==2 && fake.invalidates==150);
        }
        if(fail>=9)assert(p1_pcm.fault);
    }else{
        if(reject)assert(ok==(reject>8));
        if(timeout || corrupt)assert(!released && p1_pcm.expired);
        if((timeout||corrupt) && fake.got)assert(!fake.put && p1_pcm.allocated);
    }
    p1_pcm_after_shutdown();p1_pcm_after_shutdown();
    assert(fake.got==fake.put);
    for(unsigned n=0;n<sizeof pcm_pages;n++)
        assert(pcm_pages[n]==(fake.cleans && n<32768?0:0xda));
}
int main(void){
    for(unsigned n=0;n<=21;n++)run(n,0,0,0);
    for(unsigned n=1;n<=12;n++){run(0,n,0,0);run(0,0,n,0);run(0,0,0,n);}
    puts("58 PCM and APR cases passed");
}
