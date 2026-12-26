#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <assert.h>
#include <string.h>
#include "p1-packet.h"
static unsigned cases;
static void sample(uint8_t *f,size_t n,enum p1_packet_kind kind) {
    assert(p1_packet_class(f,n,n)==kind);
    for(size_t i=0;i<n;i++) {
        uint8_t b[128];memcpy(b,f,i);
        enum p1_packet_kind k=p1_packet_class(b,i,n);
        assert(k==P1_OTHER||k==kind);
        assert(p1_packet_class(b,i,i)==P1_OTHER);
    }
    cases++;
}
static void w(uint8_t *p,unsigned n) {p[0]=n>>8;p[1]=n;}
int main(void) {
    uint8_t b[160]={0},*ip=b+14;
    w(b+12,0x0806);w(ip,1);w(ip+2,0x0800);ip[4]=6;ip[5]=4;
    w(ip+6,1);sample(b,42,P1_ARP_REQUEST);w(ip+6,2);sample(b,42,P1_ARP_REPLY);
    w(ip+6,3);sample(b,42,P1_OTHER);
    for(int v=0;v<3;v++) {
        memset(b,0,sizeof(b));
        size_t h=v==0?20:v==1?60:40, n=14+h;
        uint8_t *l=ip+h,*proto=ip+(v==2?6:9),*plen=ip+(v==2?4:2);
        unsigned a=v==2?0:(unsigned)h;
        w(b+12,v==2?0x86dd:0x0800);ip[0]=v==2?0x60:0x40+h/4;
        *proto=17;w(plen,a+20);w(l+4,20);w(l,68);w(l+2,67);
        sample(b,n+20,v==2?P1_OTHER:P1_DHCP);w(l,67);w(l+2,68);
        sample(b,n+20,v==2?P1_OTHER:P1_DHCP);
        w(l+2,53);sample(b,n+20,P1_DNS);
        w(l+2,443);sample(b,n+20,P1_QUIC_PORT);
        w(l+4,21);sample(b,n+20,P1_OTHER);
        *proto=6;l[12]=0x50;l[13]=2;sample(b,n+20,P1_HTTPS_SYN);
        l[13]=18;sample(b,n+20,P1_HTTPS_SYNACK);
        l[13]=20;sample(b,n+20,P1_HTTPS_RST);
        l[13]=16;sample(b,n+20,P1_OTHER);
        w(plen,a+21);sample(b,n+21,P1_HTTPS_DATA);
        l[12]=0x60;sample(b,n+21,P1_OTHER);
        if(v!=2) {ip[6]=0x20;l[12]=0x50;sample(b,n+21,P1_OTHER);ip[6]=0;*proto=1;l[0]=3;}
        else {*proto=58;l[0]=135;sample(b,n+21,P1_NDP);l[0]=1;}
        sample(b,n+21,P1_ICMP_ERROR);
    }
    /* Run short prefixes adjacent to ASan redzones; no alignment assumed. */
    for(unsigned n=0;n<120;n++) {
        for(unsigned skip=0;skip<3;skip++) {
            uint8_t *p=__builtin_malloc(n+skip+1);
            memcpy(p+skip+1,b,n);
            assert(p1_packet_class(p+skip+1,n,n)<P1_PACKET_KINDS);
            __builtin_free(p);
        }
    }
    printf("P1 traffic classifier: %u cases plus 360 shortened/unaligned buffers\n",cases);
}
