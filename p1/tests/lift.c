#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <assert.h>
#include "../src/p1-position.h"
int main(void) {
    uint8_t packet[78];
    assert(fread(packet,1,sizeof packet,stdin)==sizeof packet);
    struct p1_curve c={0}; struct p1_location loc={0};
    for (unsigned i=0;i<sizeof packet;i++) {
        assert(!p1_curve_read(&c,packet,i));
        for (unsigned j=0;j<8;j++) {
            packet[i]^=(1u<<j);assert(!p1_curve_read(&c,packet,sizeof packet));packet[i]^=(1u<<j);
        }
    }
    assert(!p1_curve_read(&c,NULL,78));
    assert(p1_curve_read(&c,packet,sizeof packet));
    unsigned prev=0;
    for (unsigned i=0;i<9;i++) {
        for (int t=0;t<=128;t++) {
            int16_t v[3]={0};
            for (unsigned k=0;k<3;k++) v[k]=(int16_t)((c.row[i][k]*(128-t)+c.row[i+1][k]*t)/128);
            assert(p1_locate(&c,v,&loc));
            assert(loc.q10>=prev && loc.q10<=9*1024 && loc.error2<=4);
            assert(!loc.home || loc.q10<1024);
            assert(!loc.top || loc.q10>8*1024);
            prev=loc.q10;
        }
    }
    assert(loc.top && !loc.home && prev==9*1024);
    unsigned lo=10240,hi=0;
    for (unsigned i=0;i<8;i++) {
        int16_t sample[3];assert(fread(sample,1,6,stdin)==6);
        assert(p1_locate(&c,sample,&loc) && loc.home && !loc.top);
        if (loc.q10<lo)lo=loc.q10;
        if (loc.q10>hi)hi=loc.q10;
    }
    assert(hi-lo<128 && fgetc(stdin)==EOF);
    int16_t invalid[3]={0};
    assert(!p1_locate(&c,invalid,&loc));
    for (unsigned i=0;i<8;i++) {
        for (unsigned j=0;j<3;j++) invalid[j]=(i>>j)&1 ? INT16_MAX : INT16_MIN;
        assert(!p1_locate(&c,invalid,&loc));
    }
    puts("Hall feedback: 8 recorded rest samples, 1161 segment points, 624 bit errors, 78 short packets and 9 invalid fields passed");
}
