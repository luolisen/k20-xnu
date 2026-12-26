/* Replay only previously observed points. Do not invent the gap between
 * 142 and 144 or infer a successful return from a truncated trajectory. */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include "../src/p1-position.h"
#include "../src/p1-travel.h"
#include "../src/p1-front-position.h"

int main(void) {
    struct p1_curve c;
    uint8_t packet[78];
    assert(fread(packet,1,78,stdin)==78 && p1_curve_read(&c,packet,78));
    unsigned count[7]={0},secondary=0;
    struct p1_travel_policy s={0};
    struct p1_travel_position pos={0};
    unsigned prior=99;
    uint32_t starts[3];
    assert(fread(starts,4,3,stdin)==3);
    assert(p1_return_point(&c,c.row[10],c.row[0],&pos) && pos.bottom);
    for (;;) {
        uint32_t r[3]={0};
        int16_t v[3];
        if (fread(r,4,3,stdin)!=3) {assert(feof(stdin));break;}
        assert(fread(v,2,3,stdin)==3);
        unsigned k=r[0];
        assert(k<7 && (prior==99 || prior<=k));
        struct p1_location loc;
        if (!p1_locate(&c,v,&loc)) {
            assert(k==4);
            assert(!p1_front_position(&c,false,v,&pos));
            secondary++;
        }
        assert(p1_front_position(&c,k>=4,v,&pos) && pos.q==r[2]);
        if(k==0 || k==6 || (k==5 && count[k]==11)) assert(pos.bottom);
        if(k==3 || k==4 || (k==1 && count[k]>=15)) assert(!pos.bottom);
        assert(p1_front_near(v,v));
        if (k==2) assert(pos.top);
        if (k==3) assert(!pos.top && !pos.bottom && p1_return_origin(&c,v));
        if (r[1]) {
            if (prior!=k)p1_travel_policy_init(&s,k>=4,starts[k==1?0:k==4?1:2]);
            if (!p1_travel_feed(&s,&pos,r[1])) {
                fprintf(stderr,"feed %u at %u fault=%u\n",k,count[k],s.fault);return 2;
            }
            assert(!s.settled_limit);
        }
        count[k]++;prior=k;
    }
    assert(count[0]==32 && count[1]==80 && count[2]==16 && count[3]==40 &&
        count[4]==71 && count[5]==12 && count[6]==8 && secondary==17);
    int16_t v[3]={0};
    assert(!p1_front_position(&c,true,v,&pos));
    for (unsigned i=0;i<8;i++) {
        for(unsigned j=0;j<3;j++)v[j]=i&(1u<<j)?32767:-32768;
        assert(!p1_front_position(&c,true,v,&pos) && !p1_front_position(&c,false,v,&pos));
    }
    printf("Real trajectories 80+71+12, 17 corroborated, 40 protruding samples rejected as home, 40 parked samples recognized\n");
}
