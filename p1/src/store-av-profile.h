/* Shared by the release Camera defaults and media bridge. The loader
 * supplies the data geometry and independently validates the slot. */
#ifndef P1_STORE_AV_PROFILE_H
#define P1_STORE_AV_PROFILE_H
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
static bool p1_store_av_args(char *args) {
    static const char *const required[]={
        "p1_slim=10","p1_av=2","ufs_write=0","cam=5","cam_session=1","cam_af=3",
        "cam_warmup=4","sound=4","sound_below=240","sound_gain=0","adsp=1",
        "modem=0","p1_rmtfs=1","ipa_preboot=2","var_hfs=ufs_darwin_data","wifi=1","ufs=2"
    };
    static const char *const forbidden[]={"p1_camdiag","cam_front","p1_join","p1_ui_guard","cam_hall",
        "p1_cut","p1_cycle","p1_retract","p1_from_top","touch_lat","touch_exit","loader_return",
        "p1_hobs","ufs_native","rec_","mic=","p1_gsi","p1_wan","p1_rf","p1_nfc"};
    if(!args || !*args)return false;
    unsigned mask=0,vol=0;
    char *hold=NULL;
    for(char *p=strtok_r(args," ",&hold);p;p=strtok_r(NULL," ",&hold)) {
        for(unsigned i=0;i<sizeof(forbidden)/sizeof(*forbidden);++i)
            if(!strncmp(p,forbidden[i],strlen(forbidden[i])))return false;
        for(unsigned i=0;i<sizeof(required)/sizeof(*required);++i) {
            size_t n=strcspn(required[i],"=");
            if(strncmp(p,required[i],n) || (p[n] && p[n]!='='))continue;
            if((mask&(1u<<i)) || strcmp(p,required[i]))return false;
            mask|=1u<<i;
        }
        const char *const keys[]={"p1_bus","p1_md","p1_inline","p1_gen"};
        const char *const ram[]={"p1_bus=2","p1_md=1","p1_inline=1","p1_gen=0"};
        const char *const disk[]={"p1_bus=3","p1_md=0"};
        for(unsigned i=0;i<4;i++) {
            size_t len=strlen(keys[i]);
            if(strncmp(p,keys[i],len) || (p[len] && p[len]!='='))continue;
            if(vol&(0x11u<<i))return false;
            if(!strcmp(p,ram[i]))vol|=1u<<i;
            else if(i<2 && !strcmp(p,disk[i]))vol|=16u<<i;
            else return false;
        }
    }
    return mask==(1u<<(sizeof(required)/sizeof(*required)))-1 && (vol==15 || vol==48);
}
#ifdef __APPLE__
#include <sys/sysctl.h>
static bool p1_store_av_running(void) {
    char args[2048]={0};
    size_t n=sizeof(args)-1;
    return !sysctlbyname("kern.bootargs",args,&n,NULL,0) && n && n<sizeof(args) &&
           p1_store_av_args(args);
}
#endif
#endif
