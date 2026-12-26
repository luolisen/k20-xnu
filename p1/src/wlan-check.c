/* Gate first enumeration on a real station and a channel list. No hardcoded
 * address. Optional passive, undirected scan, never associates or sets power. */
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <errno.h>
#include <sys/types.h>
#include <sys/socket.h>
#include <sys/ioctl.h>
#include <net/if.h>
#include <stddef.h>
#include <mach/mach_time.h>
/* Source of ABI: kernel/bsd/dev/hakios.apple80211.c in the pinned build. */
struct req { char iface[16];int32_t type,val;uint32_t length;void *data __attribute__((aligned(8))); };
struct channel {uint32_t version,number,flags;};
struct channels {uint32_t version,count;struct channel items[401];uint32_t padding;};
struct scan_result {
    uint32_t version;struct channel channel;
    uint16_t noise_known;int16_t noise,snr,rssi;uint16_t beacon,capability;
    uint8_t bssid[6],rate_count,pad;uint32_t rates[15];
    uint8_t name_len,name[32],pad2[3];uint32_t age_ms;
    uint8_t flags,pad3;uint16_t element_len;uint8_t elements[1024];
};
_Static_assert(sizeof(struct scan_result)==1164 && offsetof(struct scan_result,name_len)==96 &&
               offsetof(struct scan_result,elements)==140,"scan result ABI");
struct scan_request {
    uint32_t version,bss_type;uint8_t bssid[6],pad[2];uint32_t name_len;uint8_t name[32];
    uint32_t type,phy;uint16_t dwell,pad2;uint32_t rest,count;struct channel channels[400];
    uint64_t flags;uint32_t pad3,name_count;uint8_t names[10][56];uint32_t short_name,pad4;
};
_Static_assert(sizeof(struct req)==40 && sizeof(struct channels)==4824 && sizeof(struct scan_request)==5456 &&
    offsetof(struct scan_request,type)==52 && offsetof(struct scan_request,channels)==72,"Apple80211 ABI");
static int call(int s,int set,int type,void *data,uint32_t size) {
    struct req q={.iface="en0",.type=type,.length=size,.data=data};
    return ioctl(s,set?0x802869c8u:0xc02869c9u,&q)==0?0:errno;
}
static unsigned millis(void) {
    mach_timebase_info_data_t info;
    if(mach_timebase_info(&info)!=KERN_SUCCESS || !info.denom)return 0;
    return (unsigned)((double)mach_absolute_time()*info.numer/info.denom/1000000.);
}
int main(int argc,char **argv) {
    setvbuf(stdout,NULL,_IONBF,0);
    int passive=argc==2 && !strcmp(argv[1],"passive");
    if(!passive && !(argc==2 && !strcmp(argv[1],"gate")))return 2;
    if(passive)sleep(32);
    unsigned start=millis(),index=0;
    uint32_t power[6]={0};static struct channels c;
    int rc=ENXIO,prc=ENXIO;
    for(unsigned i=0;i<(passive?1u:160u);i++){
        index=if_nametoindex("en0");
        if(index) {
            int s=socket(AF_INET,SOCK_DGRAM,0);
            if(s>=0) {
                prc=call(s,0,19,power,sizeof(power));
                rc=call(s,0,27,&c,sizeof(c));
                close(s);
                if(!prc && !rc && power[0]==1 && power[1]==1 && power[2] && c.version==1 && c.count && c.count<=401)break;
            }
        }
        if(!passive)usleep(100000);
    }
    int ready=index && !rc && !prc && power[0]==1 && power[1]==1 && power[2] && c.version==1 && c.count && c.count<=401;
    printf("K20/P1 WLAN gate passive=%d ready=%d en0=%u power=%u channels=%u elapsed_ms=%u rc=%d prc=%d\n",
           passive,ready,index,power[2],c.count,millis()-start,rc,prc);
    /* Do not block userland over a missing radio. */
    if(!passive || !ready)return 0;
    int s=socket(AF_INET,SOCK_DGRAM,0);if(s<0)return 1;
    static struct scan_request scan={.version=1,.type=2};
    rc=call(s,1,10,&scan,sizeof(scan));
    printf("K20/P1 WLAN passive request rc=%d\n",rc);
    if(rc){close(s);return 1;}
    /* Dedicated bring-up image only. SCAN_RESULT uses a shared cursor. Do
     * not run this probe in an interactive image with a user scanning. */
    sleep(12);
    unsigned n=0,low=0,high=0,invalid=0;
    for(;n<=128;n++){
        struct scan_result r={.element_len=1024};
        rc=call(s,0,11,&r,sizeof(r));
        if(rc)break;
        unsigned band=r.channel.flags&0x18;
        int supported=0;
        for(unsigned i=0;i<c.count;i++)
            if(c.items[i].number==r.channel.number && (c.items[i].flags&0x18)==band)supported=1;
        if(r.version!=1 || r.channel.version!=1 || !supported || r.name_len>sizeof(r.name) ||
           r.element_len>sizeof(r.elements) || r.rate_count>15 || (band!=8 && band!=16)) invalid++;
        else if(band==8)low++;
        else high++;
    }
    close(s);
    printf("K20/P1 WLAN results=%u low=%u high=%u invalid=%u end=%d\n",n,low,high,invalid,rc);
    return invalid||!n||rc!=EIO?1:0;
}
