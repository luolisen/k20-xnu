/* Do not emit addresses, packet contents, network names or subscriber data. */
#include <stdio.h>
#include <stdint.h>
#include <sys/types.h>
#include <sys/sysctl.h>
#include <sys/socket.h>
#include <net/if.h>
#include <ifaddrs.h>
#include <string.h>
#include <unistd.h>
#ifdef P1_LINK_HEALTH
#include "link-health.h"
#endif
static int value(const char *key) {
    int v=0;
    size_t n=sizeof(v);
    return sysctlbyname(key,&v,&n,NULL,0) || n!=sizeof(v)?-1:v;
}
static long long counter(const char *key) {
    int64_t v=0;
    size_t n=sizeof(v);
    return sysctlbyname(key,&v,&n,NULL,0) || n!=sizeof(v)?-1:v;
}
int main(void) {
    setvbuf(stdout,NULL,_IONBF,0);
    for(unsigned tick=0;tick<120;tick++) {
        sleep(tick<30?5:30);
        unsigned en=if_nametoindex("en0"),up=0,running=0,ipv4=0;
        struct ifaddrs *list=NULL;
        if(!getifaddrs(&list)) {
            for(struct ifaddrs *i=list;i;i=i->ifa_next) {
                if(!i->ifa_name || strcmp(i->ifa_name,"en0"))continue;
                up|=!!(i->ifa_flags&IFF_UP);running|=!!(i->ifa_flags&IFF_RUNNING);
                ipv4|=i->ifa_addr && i->ifa_addr->sa_family==AF_INET;
            }
#ifdef P1_LINK_HEALTH
            link_sample(tick,list,en);
#endif
            freeifaddrs(list);
        }
        printf("K20/P1 radio tick=%u bt=%d en0=%u up=%u running=%u ipv4=%u bytes=%lld ioerr=%lld writes=%lld soc=%d c=%d\n",
            tick,value("hw.raphael_bt_ready"),en,up,running,ipv4,counter("kern.hakios.ufs_bytes"),
            counter("kern.hakios.ufs_errors"),counter("kern.hakios.ufs_writes"),
            value("kern.hakios.battery_soc"),value("kern.hakios.battery_temperature_c"));
        if(tick<6 || tick%6==0)
            printf("K20/P1 cell sim=%d slot=%d mode=%d up=%d registered=%d data=%d rat=%d ipa=%d stage=%d resources=%d\n",
                value("kern.hakios.sim_state"),value("kern.hakios.sim_slot"),value("kern.hakios.modem_mode"),
                value("kern.hakios.cellular_up"),value("kern.hakios.cellular_registered"),
                value("kern.hakios.cellular_data"),value("kern.hakios.cellular_radio"),
                value("kern.hakios.ipa_boot_state"),value("kern.hakios.ipa_stage"),value("kern.hakios.ipa_resource_count"));
    }
    return 0;
}
