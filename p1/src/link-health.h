/* Passive observations from the running OS. Log counts, never addresses,
 * network names, contents, credentials, DNS names or subscriber data. */
#ifndef P1_LINK_HEALTH_H
#define P1_LINK_HEALTH_H
#include <CoreFoundation/CoreFoundation.h>
#include <arpa/inet.h>
#include <mach/mach.h>
#include <net/if_var.h>
#include <sys/ioctl.h>
#include <errno.h>
#include <stddef.h>
/* Same public library entry points used by the pinned net_test.m. */
typedef const struct __SCDynamicStore *SCDynamicStoreRef;
extern SCDynamicStoreRef SCDynamicStoreCreate(CFAllocatorRef,CFStringRef,void *,void *);
extern CFPropertyListRef SCDynamicStoreCopyValue(SCDynamicStoreRef,CFStringRef);
static CFTypeRef field_of(CFPropertyListRef d,CFStringRef k,CFTypeID wanted) {
    if(!d||CFGetTypeID(d)!=CFDictionaryGetTypeID())return NULL;
    CFTypeRef val=CFDictionaryGetValue((CFDictionaryRef)d,k);
    return val&&CFGetTypeID(val)==wanted?val:NULL;
}
/* Query the driver through its existing read-only SIOCGA80211 request #16.
 * This records what the port exports, not the interpretation by wifid. */
static int station_signal(int *rssi,int *unit) {
    struct {uint32_t version,radios,unit;int32_t each[4],all,ext[4],all_ext;} a={0};
    struct {char name[16];int32_t type,value;uint32_t len;void *data __attribute__((aligned(8)));} q={
        .name="en0",.type=16,.len=sizeof(a),.data=&a};
    _Static_assert(sizeof(q)==40 && offsetof(__typeof__(q),data)==32 && sizeof(a)==52,"Apple80211 ABI");
    int s=socket(AF_INET,SOCK_DGRAM,0);
    if(s<0)return errno;
    int rc=ioctl(s,0xc02869c9u,&q)?errno:0;
    close(s);
    if(rc)return rc;
    if(a.version!=1||a.radios!=1||a.each[0]!=a.all||a.all!=a.all_ext)return EPROTO;
    *rssi=a.all;*unit=(int)a.unit;
    return 0;
}
static void link_sample(unsigned tick, const struct ifaddrs *list, unsigned en) {
    int primary=-1,router=-1,dns=-1,local=0,unicast=0,global6=0,stats=0;
    uint32_t ipk=0,opk=0,ibytes=0,obytes=0,ie=0,oe=0;
    for(const struct ifaddrs *p=list;p;p=p->ifa_next) {
        if(!p->ifa_name||strcmp(p->ifa_name,"en0")||!p->ifa_addr)continue;
        if(p->ifa_addr->sa_family==AF_INET&&p->ifa_addr->sa_len>=sizeof(struct sockaddr_in)) {
            uint32_t ip=ntohl(((const struct sockaddr_in *)p->ifa_addr)->sin_addr.s_addr);
            if((ip>>16)==0xa9fe)local++;
            else if(ip>>24 && (ip>>24)!=127 && (ip>>24)<224)unicast++;
        } else if(p->ifa_addr->sa_family==AF_INET6&&p->ifa_addr->sa_len>=sizeof(struct sockaddr_in6)) {
            const struct in6_addr *a=&((const struct sockaddr_in6 *)p->ifa_addr)->sin6_addr;
            if(!IN6_IS_ADDR_UNSPECIFIED(a)&&!IN6_IS_ADDR_LOOPBACK(a)&&!IN6_IS_ADDR_LINKLOCAL(a)&&!IN6_IS_ADDR_MULTICAST(a))global6++;
        } else if(p->ifa_addr->sa_family==AF_LINK&&p->ifa_data) {
            const struct if_data *v=p->ifa_data;
            ipk=v->ifi_ipackets;opk=v->ifi_opackets;ibytes=v->ifi_ibytes;obytes=v->ifi_obytes;
            ie=v->ifi_ierrors;oe=v->ifi_oerrors;stats=1;
        }
    }
    SCDynamicStoreRef st=SCDynamicStoreCreate(NULL,CFSTR("P1LinkHealth"),NULL,NULL);
    if(st) {
        CFPropertyListRef v=SCDynamicStoreCopyValue(st,CFSTR("State:/Network/Global/IPv4"));
        CFTypeRef dev=field_of(v,CFSTR("PrimaryInterface"),CFStringGetTypeID());
        primary=dev&&CFEqual(dev,CFSTR("en0"));
        CFStringRef gateway=field_of(v,CFSTR("Router"),CFStringGetTypeID());
        router=gateway&&CFStringGetLength(gateway)>0;
        if(v)CFRelease(v);
        v=SCDynamicStoreCopyValue(st,CFSTR("State:/Network/Global/DNS"));
        CFArrayRef a=field_of(v,CFSTR("ServerAddresses"),CFArrayGetTypeID());
        dns=a?(int)CFArrayGetCount(a):0;
        if(v)CFRelease(v);
        CFRelease(st);
    }
    int rssi=0,unit=-1,err=en?station_signal(&rssi,&unit):ENXIO;
    printf("P1link: tick=%u enumerated=%d local4=%d unicast4=%d nonlocal6=%d primary=%d router=%d dns=%d signal_rc=%d unit=%d signal=%d stats=%d packets=%u/%u bytes=%u/%u errors=%u/%u\n",
           tick,list!=NULL,local,unicast,global6,primary,router,dns,err,unit,rssi,stats,ipk,opk,ibytes,obytes,ie,oe);
    vm_statistics64_data_t v={0};
    mach_msg_type_number_t count=HOST_VM_INFO64_COUNT;
    mach_port_t host=mach_host_self();
    kern_return_t kr=host_statistics64(host,HOST_VM_INFO64,(host_info64_t)&v,&count);
    mach_port_deallocate(mach_task_self(),host);
    printf("P1vm: tick=%u rc=%d words=%u page=%u free=%u active=%u inactive=%u wired=%u purgeable=%u compressed=%u pageouts=%llu\n",
           tick,kr,count,(unsigned)vm_page_size,v.free_count,v.active_count,v.inactive_count,v.wire_count,
           v.purgeable_count,v.compressor_page_count,(unsigned long long)v.pageouts);
}
#endif
