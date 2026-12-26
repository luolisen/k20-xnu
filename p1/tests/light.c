#include <assert.h>
#include <stdio.h>
#include "p1-light-policy.h"
int main(void) {
    assert(p1_light_percent(NAN)<0 && p1_light_percent(-1)<0 && p1_light_percent(INFINITY)<0);
    int last=0;
    for (int i=0;i<100000;i++) {
        int next=p1_light_percent(i*0.25);
        assert(next>=last && next>=4 && next<=100);last=next;
    }
    assert(last==100);
    struct p1_light_policy p={0};int current=20;
    for (unsigned t=0;t<2200;t+=100) assert(!p1_light_step(&p,t,10000,current,true));
    assert(p1_light_step(&p,2200,10000,current,true)==25);
    p.observed=current=25;p.update=2200;
    assert(!p1_light_step(&p,2400,10000,current,true));
    assert(!p1_light_step(&p,3800,10000,52,true));
    for(unsigned t=4000;t<15000;t+=100)assert(!p1_light_step(&p,t,10000,52,true));
    for(unsigned t=15000;t<19000;t+=100)assert(!p1_light_step(&p,t,10,52,true));
    assert(p1_light_step(&p,19000,10,52,true)==47);
    assert(!p1_light_step(&p,19001,10,52,false));
    assert(!p1_light_step(&p,20000,10,52,true));
    assert(!p1_light_step(&p,19000,10,52,true));
    struct p1_light_policy q={0};
    assert(!p1_light_step(&q,1000,1,50,true));
    assert(!p1_light_step(&q,1050,1,30,true) && q.hold==11050);
    assert(!p1_light_step(&q,9000,1,70,true) && q.hold==19000);
    assert(!p1_light_step(&q,11100,10000,70,true));
    assert(!p1_light_step(&q,19000,10000,70,true));
    assert(p1_light_step(&q,21000,10000,70,true)==75);
    q.observed=75;q.update=21000;
    assert(!p1_light_step(&q,22250,2,75,true));
    assert(!p1_light_step(&q,26249,2,75,true));
    assert(p1_light_step(&q,26250,2,75,true)==70);
    puts("ALS: 100000 monotone samples, 2/4 s debounce, manual override, suspend and clock recovery passed");
}
