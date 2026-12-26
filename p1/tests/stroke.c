#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
struct p1_location {unsigned q10,nearest;uint64_t error2;bool home,top;};
#include "../src/p1-stroke.h"
static bool feed(struct p1_pilot *s,int pos,unsigned dt) {
    bool stop;
    struct p1_location p={.home=true,.q10=pos,.nearest=pos>512};
    bool ok=p1_pilot_feed(s,&p,s->last+dt,&stop);
    if (!ok || (s->phase!=P1_RISE && s->phase!=P1_FALL))assert(stop);
    return ok;
}
static struct p1_pilot at(enum p1_phase phase) {
    struct p1_pilot s={0};
    for (int i=0;i<8;i++)assert(feed(&s,506+2*(i%2),10));
    assert(s.base==507 && s.phase==P1_RISE);
    if (phase==P1_RISE)return s;
    for(int i=1;i<=4;i++)assert(feed(&s,507+10*i,10));
    assert(s.phase==P1_COAST);
    if (phase==P1_COAST)return s;
    for(int i=0;i<8;i++)assert(feed(&s,546+2*(i%2),10));
    assert(s.phase==P1_FALL && s.away==547);
    if (phase==P1_FALL)return s;
    for(int i=1;i<=4;i++)assert(feed(&s,547-10*i,10));
    assert(s.phase==P1_VERIFY);
    if (phase==P1_VERIFY)return s;
    for(int i=0;i<8;i++)assert(feed(&s,506+2*(i%2),10));
    assert(s.phase==P1_DONE && s.closed && s.back==507);
    return s;
}
int main(void) {
    struct p1_pilot s=at(P1_DONE);
    assert(!feed(&s,507,10) && s.trip==P1_INVALID_STATE);
    for(int ph=P1_RISE;ph<=P1_VERIFY;ph++) {
        for (unsigned dt=0;dt<100;dt++) {
            s=at(ph);int q=(ph==P1_COAST || ph==P1_FALL)?547:507;
            assert(feed(&s,q,dt)==(dt>=5 && dt<=16));
            if (s.trip)assert(s.trip==P1_INTERVAL && !feed(&s,507,10));
        }
        for(unsigned bad=0;bad<4;bad++){
            bool stop=false;
            s=at(ph);
            struct p1_location p={.home=bad!=1,.top=bad==2,.nearest=bad==3?2:0,.q10=507};
            assert(!p1_pilot_feed(&s,bad?&p:NULL,s.last+10,&stop) && stop);
            assert(s.trip==(bad?P1_FIELD:P1_NO_DATA) && !s.closed);
        }
    }
    s=at(P1_RISE);assert(feed(&s,530,10) && !feed(&s,513,10) && s.trip==P1_REVERSE);
    s=at(P1_RISE);assert(!feed(&s,652,10) && s.trip==P1_LIMIT);
    s=at(P1_RISE);assert(feed(&s,572,10) && s.phase==P1_COAST);
    s=at(P1_FALL);assert(!feed(&s,565,10) && s.trip==P1_REVERSE);
    s=at(P1_FALL);assert(feed(&s,510,10) && s.phase==P1_VERIFY);
    s=at(P1_FALL);assert(!feed(&s,482,10) && s.trip==P1_LIMIT);
    s=at(P1_VERIFY);for(int i=1;i<=8;i++)assert(feed(&s,530,10)==(i<8));
    assert(s.trip==P1_NOT_HOME);
    s=at(P1_COAST);for(int i=1;i<=8;i++)assert(feed(&s,507,10)==(i<8));
    assert(s.trip==P1_STALLED);
    s=at(P1_COAST);for(int i=1;i<=8;i++)assert(feed(&s,490,10)==(i<8));
    assert(s.trip==P1_REVERSE);
    s=(struct p1_pilot){0};for(int i=1;i<=8;i++)assert(feed(&s,507,10)==(i<8));
    assert(s.trip==P1_UNSTABLE);
    s=at(P1_VERIFY);for(int i=1;i<=8;i++)assert(feed(&s,507+25*(i%2),10)==(i<8));
    assert(s.trip==P1_UNSTABLE);
    puts("Stroke policy: fresh baseline, 400 timing cases, lost and invalid samples, both directions, settle and obstruction checks passed");
}
