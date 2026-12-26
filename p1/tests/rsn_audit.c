#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <sys/hakios.sta.h>
#include "p1-rsn-audit.h"

static void bad(const uint8_t *p, unsigned n)
{
    struct p1_rsn_summary s={.group=99};
    assert(!p1_rsn_decode(p,n,&s) && s.group==99);
}

int main(void)
{
    uint8_t sample[]={ 0,1,'x', 48,24,1,0, 0,15,172,2, 2,0, 0,15,172,4, 0,15,172,2,
        1,0, 0,15,172,2, 128,0, 1,1,12 };
    struct p1_rsn_summary s;
    assert(p1_rsn_decode(sample,sizeof(sample),&s));
    assert(s.group==2 && s.pair_mask==20 && s.akm_mask==4 && s.pairs==2 && s.akms==1 && s.caps==128);
    for (unsigned i=0;i<sizeof(sample);i++) if (i!=29) bad(sample,i);
    bad(sample,1025);
    uint8_t a[1025]={0};
    for (unsigned i=0;i<2;i++) {
        memcpy(a+i*sizeof(sample),sample,sizeof(sample));
    }
    bad(a,2*sizeof(sample));
    for (int i=0;i<256;i++) {
        sample[10]=i;
        assert(p1_rsn_decode(sample,sizeof(sample),&s)==(i<32));
        if (i<32) assert(s.group==(unsigned)i);
    }
    sample[10]=4;
    const int idx[]={5,6,7,8,9,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26};
    for (unsigned j=0;j<sizeof(idx)/sizeof(idx[0]);++j) {
        int i=idx[j]; uint8_t save=sample[i]; sample[i]=255;
        bad(sample,sizeof(sample)); sample[i]=save;
    }
    memcpy(a,sample,29);
    a[4]=46; a[29]=1; a[30]=0; memset(a+31,0x5a,16);
    a[47]=0; a[48]=15; a[49]=172; a[50]=6;
    assert(p1_rsn_decode(a,51,&s) && s.group==4 && s.akm_mask==4);
    a[29]=2;bad(a,51);a[29]=1;
    for (unsigned n=30;n<51;n++) {
        a[4]=n-5;
        if (n==47) assert(p1_rsn_decode(a,n,&s)); else bad(a,n);
    }
    struct hakios_sta_join q={.ssid={'x'},.ssid_length=1};
    struct hakios_sta_bss b={.ssid={'x'},.ssid_length=1,.elements_length=sizeof(sample),.frequency=2462};
    struct p1_rsn_match m={.request=&q};
    memcpy(b.elements,sample,sizeof(sample));
    q.bssid[4]=7; p1_rsn_heard(&b,&m);assert(!m.matches);
    b.bssid[4]=7;b.ssid_length=2;p1_rsn_heard(&b,&m);assert(!m.matches);
    b.ssid_length=1; b.ssid[0]='y';p1_rsn_heard(&b,&m);assert(!m.matches);
    b.ssid[0]='x';p1_rsn_heard(&b,&m);
    assert(m.matches==1 && m.valid && m.frequency==2462 && m.summary.group==4);
    p1_rsn_heard(&b,&m);assert(m.matches==2 && !m.valid);
    b.ssid_length=q.ssid_length=33;p1_rsn_heard(&b,&m);assert(m.matches==2);
    /* Exercise all possible IE lengths and trailing bounds with deterministic input. */
    unsigned seed=77;
    for (unsigned n=0;n<=1024;n++) {
        for (unsigned i=0;i<n;i++) {seed=seed*1664525u+1013904223u; a[i]=(uint8_t)(seed>>24);}
        if (n>1) a[0]=48;
        (void)p1_rsn_decode(a,n,&s);
    }
    puts("RSN audit: IE bounds, suite lists, optional fields and exact request scope passed");
}
