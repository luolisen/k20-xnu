/* Compiled immediately after the two actual Raphael routines. */
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
static int16_t data[1920];
static uint64_t compare(uint32_t ch) {
    uint64_t energy = 0;
    for (int k=0;k<40;k++) {
        for(int i=0;i<960;i++) {
            int16_t x=(int16_t)lrint(4096.0*sin(2.0*M_PI*600.0*i/48000.0));
            data[2*i]=ch&1?x:0;
            data[2*i+1]=ch&2?x:0;
        }
        raphael_fold(data,960);
        hakios_guard_process(data,960);
        raphael_limit(data,960,raphael_gain(0));
        for(int i=0;i<960;++i){
            int y=data[2*i];
            assert(y==data[2*i+1]&&y>=-4096&&y<=4096);
            if(k>=10)energy+=(int64_t)y*y;
        }
    }
    return energy;
}
int main(void) {
    int checks=0;
    for(int i=-32768;i<=32767;i++) {
        int v[]={i,0,-32768,32767,-1,1, i==-32768?32767:-i};
        for(unsigned j=0;j<sizeof(v)/sizeof(v[0]);j++) {
            int16_t buf[]={11,i,v[j],v[j],i,13};
            raphael_fold(buf+1,2);
            int ref=(i+v[j])/2;
            assert(buf[0]==11&&buf[5]==13);
            for(int k=1;k<=4;k++)assert(buf[k]==ref);
            ++checks;
        }
    }
    assert(raphael_distinct>0);
    hakios_guard_configure(true,0);
    hakios_guard_attenuation(0);
    below=240;
    assert(raphael_gain(0)==33954662);
    uint64_t a=compare(1),b=compare(2),both=compare(3);
    assert(a && b && both && a==b && both>3*a && both<5*a);
    assert(!raphael_different_slots&&raphael_post_peak<=1037);
    int16_t extreme[]={32767,32767,-32768,-32768};
    raphael_limit(extreme,2,1u<<30);
    assert(extreme[0]==4096&&extreme[1]==4096&&extreme[2]==-4096&&extreme[3]==-4096);
    raphael_limit(extreme,2,0);
    assert(extreme[0]==0&&extreme[1]==0&&extreme[2]==0&&extreme[3]==0);
    printf("%d %llu %llu %llu\n",checks,(unsigned long long)a,(unsigned long long)b,(unsigned long long)both);
}
