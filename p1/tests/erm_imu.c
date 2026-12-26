#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include <assert.h>
#include <stdio.h>
#include "p1-erm-imu.h"
int main(void) {
    struct p1_erm_measure m={0};
    uint64_t t=2000000;
    for (int i=-31;i<=28;i++) {
        int32_t v[]={0,0,9810};
        if (i==2) v[1]=310;
        uint32_t n=100+i;
        p1_erm_add(&m,t,n,t+20000*i,n*123,3,v);
        p1_erm_add(&m,t,n,t+20000*i,n*123,3,v);
    }
    assert(!m.bad && m.largest_gap==20000 && m.serial==128);
    assert(m.win[0].count==19 && !m.win[0].sum && m.win[2].count==12 && !m.win[2].sum);
    assert(m.win[1].count==8 && m.win[1].peak==96100 && m.win[1].sum==192200 && m.win[1].peak_us==40000);
    const int32_t zero[3]={0};
    p1_erm_add(&m,t,130,t+600000,19000,3,zero);
    assert(m.bad==1);
    p1_erm_add(&m,t,131,t+620000,19000,3,zero);
    assert(m.bad==2);
    p1_erm_add(&m,t,132,t+640000,20000,0,zero);
    assert(m.bad==3);
    int32_t huge[3]={INT32_MIN,0,0};
    p1_erm_add(&m,t,133,t+660000,21000,3,huge);
    assert(m.bad==4);
    puts("ERM IMU difference, phase, overlap, gap, clock, quality and range checks passed");
}
