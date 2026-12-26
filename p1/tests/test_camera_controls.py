"""Exercise the actual CoreFoundation control parser under concurrent access."""
from pathlib import Path
import sys,subprocess,tempfile,unittest
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
from pack_ram import S

class CameraControls(unittest.TestCase):
    def build_and_run(self,sanitizer):
        src=(S/'userland/src/camera_device.c').read_text()
        control=src[src.index('struct camera_settings {'):src.index('struct stream {')]
        code=r'''
#include <CoreFoundation/CoreFoundation.h>
#include <assert.h>
#include <math.h>
#include <pthread.h>
#include <string.h>
#include <stdbool.h>
#include <float.h>
''' + next(x for x in src.splitlines() if x.startswith('#define MAX_ZOOM'))+'\n'+control+r'''
static struct camera_controls c;
static CFArrayRef left,right;
static CFArrayRef input(double x,double y,double w,double h) {
    double arg[]={x,y,w,h};
    const void *keys[]={CFSTR("hStart"),CFSTR("vStart"),CFSTR("width"),CFSTR("height")};
    const void *values[4];
    for(int i=0;i<4;i++)values[i]=CFNumberCreate(NULL,kCFNumberDoubleType,arg+i);
    CFDictionaryRef d=CFDictionaryCreate(NULL,keys,values,4,&kCFTypeDictionaryKeyCallBacks,&kCFTypeDictionaryValueCallBacks);
    CFArrayRef a=CFArrayCreate(NULL,(const void **)&d,1,&kCFTypeArrayCallBacks);
    for(int i=0;i<4;i++)CFRelease(values[i]);
    CFRelease(d);
    return a;
}
static bool is(const float *v,float x,float y,float x1,float y1) {
    const float want[]={x,y,x1,y1};
    for(int i=0;i<4;i++)if(!isfinite(v[i])||fabsf(v[i]-want[i])>1.e-6f)return false;
    return true;
}
static void test(double x,double y,double w,double h,float x0,float y0,float x1,float y1) {
    CFArrayRef a=input(x,y,w,h);
    controls_window(&c,a);CFRelease(a);
    struct camera_settings v=controls_get(&c,false);
    assert(is(v.af_window,x0,y0,x1,y1));
}
static void *writer(void *ctx) {
    float old;
    for(int i=0;i<10000;i++){
        controls_window(&c,ctx?left:right);
        assert(controls_zoom(&c,ctx?2.5:1,&old));
        controls_focus(&c,ctx!=NULL,!ctx);
    }
    return NULL;
}
static void *reader(void *ctx) {
    for(int i=0;i<100000;i++){
        struct camera_settings v=controls_get(&c,ctx!=NULL);
        assert(v.zoom==1 || v.zoom==2.5f);
        assert(!v.af_locked||!v.af_now);
        assert(is(v.af_window,.1,.2,.4,.6)||is(v.af_window,.55,.45,.95,.75));
    }
    return NULL;
}
int main(void) {
    controls_init(&c);
    float old;
    struct camera_settings v=controls_get(&c,false);
    assert(v.zoom==1 && !v.af_now && !v.af_locked && is(v.af_window,.3,.3,.7,.7));
    assert(controls_zoom(&c,DBL_MAX,&old)&&old==1);
    assert(!controls_zoom(&c,NAN,&old)&&!controls_zoom(&c,INFINITY,&old));
    assert(controls_zoom(&c,-DBL_MAX,&old)&&old==16 && controls_get(&c,false).zoom==1);
    controls_focus(&c,false,true);
    assert(controls_get(&c,false).af_now && controls_get(&c,true).af_now && !controls_get(&c,true).af_now);
    controls_focus(&c,false,true);controls_focus(&c,true,false);
    v=controls_get(&c,true);assert(v.af_locked&&!v.af_now);
    controls_focus(&c,false,true);
    v=controls_get(&c,false);
    assert(!controls_claim_completion(&c,v.generation));
    v=controls_get(&c,true);
    assert(controls_claim_completion(&c,v.generation));
    assert(!controls_claim_completion(&c,v.generation));
    controls_focus(&c,false,true);v=controls_get(&c,true);
    controls_focus(&c,false,true);struct camera_settings next=controls_get(&c,true);
    assert(!controls_claim_completion(&c,v.generation));
    controls_focus(&c,true,false);
    assert(!controls_claim_completion(&c,next.generation));
    controls_focus(&c,false,false);v=controls_get(&c,true);
    assert(!controls_claim_completion(&c,v.generation));
    c.pending.generation=UINT64_MAX;
    controls_focus(&c,false,true);v=controls_get(&c,true);
    assert(v.generation==1 && controls_claim_completion(&c,1));
    test(401,493,187,250,.401,.493,.588,.743);
    test(1,995,1,1,0,.9,.1,1);
    test(-DBL_MAX,DBL_MAX,250,300,0,.7,.25,1);
    test(500,500,1000,1000,0,0,1,1);
    double invalid[]={NAN,INFINITY,-INFINITY,-1,0,1001,DBL_MAX};
    for(unsigned i=0;i<sizeof(invalid)/sizeof(invalid[0]);i++){
        test(2,3,invalid[i],200,.3,.3,.7,.7);
        test(2,3,200,invalid[i],.3,.3,.7,.7);
        if(i<3){
            test(invalid[i],3,200,200,.3,.3,.7,.7);
            test(2,invalid[i],200,200,.3,.3,.7,.7);
        }
    }
    controls_window(&c,NULL);controls_window(&c,CFSTR("bad"));
    assert(is(controls_get(&c,false).af_window,.3,.3,.7,.7));
    left=input(100,200,300,400);right=input(550,450,400,300);
    controls_window(&c,left);
    pthread_t t[4];
    for(int i=0;i<4;i++)assert(!pthread_create(t+i,NULL,i<2?writer:reader,i%2?&c:NULL));
    for(int i=0;i<4;i++)assert(!pthread_join(t[i],NULL));
    CFRelease(left);CFRelease(right);
    assert(!pthread_mutex_destroy(&c.lock));
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/'controls'
            subprocess.run(['clang','-std=c11','-g','-O1','-Wall','-Wextra','-Werror','-fsanitize='+sanitizer,
                '-fno-sanitize-recover=all','-framework','CoreFoundation','-x','c','-','-o',exe],
                input=code,text=True,check=True)
            subprocess.run([exe],check=True,timeout=60)

    def test_bad_input_and_concurrent_controls(self):
        self.build_and_run('address,undefined')

    def test_thread_sanitizer(self):
        self.build_and_run('thread')
