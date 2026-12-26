/* Temporary, offline acoustic loop check. 100 ms bins, 48 kHz mono.
 * Keep energy and amplitudes at the two known test frequencies only. */
#ifndef P1_TONE_H
#define P1_TONE_H
#include <stdint.h>
#include <math.h>
enum { P1_RATE=48000, P1_BIN=4800,P1_BINS=96, P1_LOW=650, P1_HIGH=1150 };
struct p1_band { double a,b,coefficient; };
struct p1_meter {
    struct p1_band f[2];
    uint64_t sum;
    unsigned n,count,peak;
    struct {unsigned rms,peak,low,high;} bins[P1_BINS];
};
static void p1_meter_init(struct p1_meter *m)
{
    *m=(struct p1_meter){0};
    m->f[0].coefficient=2*cos(2*M_PI*P1_LOW/P1_RATE);
    m->f[1].coefficient=2*cos(2*M_PI*P1_HIGH/P1_RATE);
}
static unsigned p1_band_result(struct p1_band *f)
{
    double e=f->a*f->a+f->b*f->b-f->coefficient*f->a*f->b;
    f->a=f->b=0;
    return (unsigned)lrint(2000*sqrt(e>0?e:0)/P1_BIN);
}
static void p1_meter_push(struct p1_meter *m,const int16_t *p,unsigned n)
{
    for(unsigned j=0;j<n && m->count<P1_BINS;++j){
        int x=p[j];
        unsigned mag=(unsigned)(x<0?-x:x);
        m->sum+=(uint64_t)mag*mag;
        if(mag>m->peak)m->peak=mag;
        for(unsigned i=0;i<2;++i){
            struct p1_band *f=m->f+i;
            double v=x+f->coefficient*f->a-f->b;
            f->b=f->a;f->a=v;
        }
        if(++m->n==P1_BIN){
            unsigned k=m->count++;
            m->bins[k].peak=m->peak;
            m->bins[k].rms=(unsigned)lrint(1000*sqrt((double)m->sum/P1_BIN));
            m->bins[k].low=p1_band_result(&m->f[0]);
            m->bins[k].high=p1_band_result(&m->f[1]);
            m->sum=m->n=m->peak=0;
        }
    }
}
static int16_t p1_tone_sample(unsigned n,unsigned pass)
{
    /* 0.9 s at each frequency, 0.6 s gap, soft 100 ms edges. Same
     * peak level as the original guarded Raphael playback check. */
    unsigned second=n>=15*P1_BIN;
    if(second)n-=15*P1_BIN;
    if(n>=9*P1_BIN)return 0;
    unsigned edge=n<9*P1_BIN-1-n?n:9*P1_BIN-1-n;
    double fade=edge<P1_BIN?(1-cos(M_PI*edge/P1_BIN))*.5:1;
    unsigned hz=second^(pass==2)?P1_HIGH:P1_LOW;
    return (int16_t)lrint(650*fade*sin(2*M_PI*hz*n/P1_RATE));
}
#endif
