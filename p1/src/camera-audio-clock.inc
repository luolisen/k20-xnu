/* 20F66 on Raphael. The 44.1 kHz pull path rounds the 48 kHz HAL periods
 * to integral samples. A slightly early render can turn an unsigned host
 * delta into 20,670,818 frames of leading zeroes. Let the AudioUnit deliver
 * its original buffers, without adding silence on this camera source.
 * The graph, timestamps, real input, AAC and file writer stay intact. */
#include <sys/sysctl.h>
#ifdef P1_STORE_AV
#include "store-av-profile.h"
static bool p1_clock_profile(void) {return p1_store_av_running();}
#else
static bool p1_clock_profile(void) {
    char args[2048]={0};size_t n=sizeof(args)-1;unsigned mask=0;
    if(sysctlbyname("kern.bootargs",args,&n,NULL,0) || !n || n>=sizeof(args))return false;
    char *hold=NULL;
    for(char *p=strtok_r(args," ",&hold);p;p=strtok_r(NULL," ",&hold)) {
        if(!strcmp(p,"p1_camdiag=1"))mask|=1;
        if(!strcmp(p,"ufs_write=0"))mask|=2;
        if(!strcmp(p,"cam_front_session=1"))mask|=4;
        if(!strcmp(p,"cam_session=1"))mask|=8;
        if(!strncmp(p,"var_hfs=",8) || !strncmp(p,"p1_bus=",7) || !strcmp(p,"ufs_write=1"))return false;
    }
    return mask==15;
}
#endif
static void p1_source_clock(id self) {
    Class cls=objc_getClass("BWAudioSourceNode");
    Ivar iv=cls?class_getInstanceVariable(cls,"_silenceFramesFillingDisabled"):NULL;
    const char *type=iv?ivar_getTypeEncoding(iv):NULL;
    ptrdiff_t offset=iv?ivar_getOffset(iv):-1;
    mach_timebase_info_data_t tb={0};
    kern_return_t status=mach_timebase_info(&tb);
    if(!p1_clock_profile() || !cls || object_getClass(self)!=cls || !iv || !type ||
       (strcmp(type,"B") && strcmp(type,"c")) || offset!=584 || class_getInstanceSize(cls)<585 ||
       status!=KERN_SUCCESS || !tb.denom || (uint64_t)tb.numer*12!=(uint64_t)tb.denom*625) {
        say("P1aclock: refused class=%u offset=%ld type=%s tb=%u/%u\n",object_getClass(self)==cls,
            (long)offset,type?type:"-",tb.numer,tb.denom);
        return;
    }
    unsigned char *field=(unsigned char *)(void *)self+offset;
    unsigned old=__atomic_load_n(field,__ATOMIC_ACQUIRE);
    if(old>1){say("P1aclock: refused value\n");return;}
    __atomic_store_n(field,1,__ATOMIC_RELEASE);
    say("P1aclock: source fill disabled=%u previous=%u tb=%u/%u\n",
        __atomic_load_n(field,__ATOMIC_ACQUIRE),old,tb.numer,tb.denom);
}
