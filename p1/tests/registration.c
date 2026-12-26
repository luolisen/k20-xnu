#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "p1-registration.h"
static struct p1_reg_sample sample={.now=5000000,.temperature=38,.ready=true,.settled=true,.serving=8};
static struct p1_reg start(unsigned test) {
    struct p1_reg s={.test=test,.mode=-1};
    for(unsigned n=1;n<=3;n++)p1_reg_read(&s,n*1000000,1,0);
    return s;
}
static struct p1_reg online(void) {
    struct p1_reg s=start(2);
    assert(p1_reg_step(&s,sample)==P1_ONCE && s.checked);
    assert(p1_reg_step(&s,sample)==P1_GET);
    p1_reg_read(&s,6000000,0,0);assert(!s.confirmed);
    s.acknowledged=true;p1_reg_read(&s,7000000,0,0);assert(s.confirmed && s.phase==P1_OBSERVE);
    return s;
}
int main(void) {
    int mode=-1;uint8_t restricted=99;
    uint8_t p[]={2,42,0,0x2d,0,15,0,2,4,0,0,0,0,0,1,1,0,1,0x11,1,0,0};
    assert(p1_reg_dms(p,sizeof p,42,0x2d,&mode,&restricted) && mode==1 && !restricted);
    for(size_t n=0;n<sizeof p;n++)assert(!p1_reg_dms(p,n,42,0x2d,&mode,&restricted));
    assert(!p1_reg_dms(p,sizeof p,43,0x2d,&mode,&restricted));
    p[21]=1;assert(p1_reg_dms(p,sizeof p,42,0x2d,&mode,&restricted) && restricted==1);
    p[21]=2;assert(!p1_reg_dms(p,sizeof p,42,0x2d,&mode,&restricted));
    p[18]=1;assert(!p1_reg_dms(p,sizeof p,42,0x2d,&mode,&restricted));
    p[5]=11;assert(p1_reg_dms(p,18,42,0x2d,&mode,&restricted) && restricted==2);
    p[5]=7;p[3]=0x2e;assert(p1_reg_dms(p,14,42,0x2e,&mode,&restricted));
    for(unsigned i=10;i<14;i++){p[i]=1;assert(!p1_reg_dms(p,14,42,0x2e,&mode,&restricted));p[i]=0;}
    struct p1_reg s=start(1);
    assert(p1_reg_step(&s,sample)==P1_GET && s.phase==P1_AUDITED && s.checked);
    for(unsigned i=0;i<256;i++)if(i!=2){s=start(i);assert(p1_reg_step(&s,sample)==P1_GET);}
    for(unsigned i=0;i<11;i++) {
        s=start(2);struct p1_reg_sample v=sample;
        switch(i){
          case 0:v.ready=false;break;case 1:v.settled=false;break;case 2:v.serving=1;break;
          case 3:s.qualified=2;break;case 4:s.restriction=1;break;case 5:v.temperature=4;break;
          case 6:v.temperature=41;break;case 7:v.now=8000000;break;case 8:v.registered=true;break;
          case 9:s.mode=6;break;case 10:s.closing=true;break;
        }
        assert(p1_reg_step(&s,v)==P1_GET && !s.checked);
    }
    struct p1_reg_sample v=sample;s=online();v.registered=v.signal=true;
    for(unsigned i=0;i<5;i++){
        v.now=8000000ull+i*1000000;v.serving++;v.signals++;v.pair++;
        p1_reg_read(&s,v.now-1,0,0);
        assert(p1_reg_step(&s,v)==(i==4?P1_RESTORE:P1_GET));
        assert(p1_reg_step(&s,v)==P1_GET && s.registered==i+1);
    }
    assert(s.phase==P1_CLOSING && s.reason==P1_ENOUGH && s.restores==1);
    p1_reg_read(&s,v.now+500000,1,0);assert(!s.returned);
    s.low_ack=true;p1_reg_read(&s,v.now+1000000,1,0);assert(s.phase==P1_CLOSING);
    p1_reg_read(&s,v.now+2000000,1,0);assert(s.phase==P1_LOW);
    assert(p1_reg_step(&s,v)==P1_GET);
    s=online();v=sample;v.now=8000000;v.registered=v.signal=true;v.signals=1;
    for(unsigned j=0;j<12;j++) {
        v.serving++;v.pair++;
        assert(p1_reg_step(&s,v)==P1_GET && s.registered<=1 && s.phase==P1_OBSERVE);
    }
    assert(!s.registered);
    for(unsigned j=0;j<4;j++){
        v.serving++;v.signals++;v.pair++;
        assert(p1_reg_step(&s,v)==P1_GET && s.registered==j+1);
    }
    v.serving++;v.signals++;v.pair+=2;
    assert(p1_reg_step(&s,v)==P1_GET && s.registered==1);
    v.registered=false;assert(p1_reg_step(&s,v)==P1_GET && s.registered==0);
    v.registered=true;v.pair=0;s.first_service=true;
    assert(p1_reg_step(&s,v)==P1_RESTORE && s.reason==P1_FIRST_SERVICE && !s.registered);
    s=online();p1_reg_close(&s,v.now,P1_FW_DOWN);v.ready=false;
    assert(p1_reg_step(&s,v)==P1_RESTORE && s.reason==P1_FW_DOWN && s.restores==1);
    struct p1_rf_cache h={.service_at=1000000,.signal_at=1000000,.mode_at=4000000,
        .pair=3,.radio=8,.dbm=-85,.bars=4};
    assert(p1_rf_visibility(&h,7500000,0,true,true,true,8)==3);
    assert(p1_rf_visibility(&h,7500001,0,true,true,true,8)==0);
    assert(p1_rf_visibility(&h,3999999,0,true,true,true,8)==0);
    assert(p1_rf_visibility(&h,5000000,0,false,true,true,8)==0);
    assert(p1_rf_visibility(&h,5000000,0,true,false,true,8)==1);
    assert(p1_rf_visibility(&h,5000000,1,true,true,true,8)==1);
    assert(p1_rf_visibility(&h,5000000,0,true,true,false,8)==1);
    assert(p1_rf_visibility(&h,5000000,0,true,true,true,5)==2);
    h.service_at=h.mode_at=7500001;
    assert(p1_rf_visibility(&h,7500001,0,true,true,true,8)==2);
    h.signal_at=h.mode_at;h.dbm=0;
    assert(p1_rf_visibility(&h,7500001,0,true,true,true,8)==2);
    for(unsigned i=0;i<7;i++) {
        s=online();v=sample;v.now=8000000;
        switch(i) {
          case 0:v.ready=false;break;case 1:v.temperature=42;break;case 2:s.restriction=1;break;
          case 3:v.now=12000000;break;case 4:v.now=95000000;s.last=v.now;break;
          case 5:s.closing=true;break;case 6:s.mode=1;break;
        }
        assert(p1_reg_step(&s,v)==P1_RESTORE && s.phase==P1_CLOSING);
        v.now+=7000000;assert(p1_reg_step(&s,v)==P1_RESTORE);
        v.now+=7000000;assert(p1_reg_step(&s,v)==P1_RESTORE);
        v.now+=7000000;assert(p1_reg_step(&s,v)==P1_GET && s.restores==3);
        v.now+=10000000;assert(p1_reg_step(&s,v)==P1_GET && s.phase==P1_ABORT);
    }
    puts("PASS one online request, DMS mode verification, thermal and protocol gates, bounded return");
}
