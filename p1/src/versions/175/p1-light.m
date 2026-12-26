/* A separate client: no fourth virtual HID service and no backboardd code.
 * RAM trial only. Native brightness requests, independently checked at DCS. */
#import <Foundation/Foundation.h>
#include <stdint.h>
#include <stdio.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <notify.h>
#include <spawn.h>
#include <sys/wait.h>
#include <crt_externs.h>
#include <sys/sysctl.h>
#include <mach/mach_time.h>
#include <dlfcn.h>
#include "p1-light.h"
#include "p1-light-policy.h"
@protocol P1Brightness
- (id)copyPropertyForKey:(NSString *)key;
@end
static int integer(const char *key) {
    int n=-1;size_t size=sizeof(n);
    return !sysctlbyname(key,&n,&size,NULL,0) && size==sizeof(n)?n:-1;
}
static int boolean(id<P1Brightness> client,NSString *key) {
    id v=[client copyPropertyForKey:key];
    if (![v isKindOfClass:[NSNumber class]]) return -1;
    return [v boolValue]?1:0;
}
static int milli(float x) {
    return isfinite(x) && x>=0 && x<=1.01f ? (int)(x*1000+0.5f):-1;
}
static int light(bool trial) {
    char args[1024]={0};size_t size=sizeof(args);
    if (sysctlbyname("kern.bootargs",args,&size,NULL,0) || size>=sizeof(args) || getuid()!=0 ||
        !strstr(args,"p1_slpi=10") || !strstr(args,"ufs_write=0") || strstr(args,"p1_bus=")) return 1;
    mach_timebase_info_data_t timebase;
    if (mach_timebase_info(&timebase) || !timebase.denom) return 2;
    double tick=(double)timebase.numer/timebase.denom/1000000.0;
    void *bks=dlopen("/System/Library/PrivateFrameworks/BackBoardServices.framework/BackBoardServices",RTLD_LAZY|RTLD_LOCAL);
    void *cb=dlopen("/System/Library/PrivateFrameworks/CoreBrightness.framework/CoreBrightness",RTLD_LAZY|RTLD_LOCAL);
    float (*current)(void)=bks?dlsym(bks,"BKSDisplayBrightnessGetCurrent"):NULL;
    float (*factor)(void)=bks?dlsym(bks,"BKSHIDServicesGetBacklightFactor"):NULL;
    void (*set)(float)=bks?dlsym(bks,"BKSDisplayBrightnessSetWithImplicitTransaction"):NULL;
    bool (*available)(void)=bks?dlsym(bks,"BKSDisplayBrightnessIsAutoBrightnessAvailable"):NULL;
    bool (*control)(void)=bks?dlsym(bks,"BKSDisplayBrightnessIsBrightnessLevelControlAvailable"):NULL;
    void (*setAuto)(bool)=bks?dlsym(bks,"BKSDisplayBrightnessSetAutoBrightnessEnabled"):NULL;
    if (trial && (!strstr(args,"p1_gnss=2") || !available || !control || !setAuto)) return 6;
    int token=-1;
    if (notify_register_check("com.apple.iokit.hid.displayStatus",&token)!=NOTIFY_STATUS_OK) token=-1;
    printf("P1light: begin=1 cb=%u bks=%u notify=%u\n",!!cb,!!(current && factor && set),token>=0);
    if (!cb || !current || !factor || !set) return 3;
    struct p1_light_policy policy={0};
    id<P1Brightness> client=nil;
    int setting=-1,automatic=-1,observed=-1,prev_near=-1,prev_enabled=-2,prev_on=-2;
    uint32_t prev_seq=0;
    unsigned step=0,updates=0,attempts=0,matched=0;
    uint64_t last_log=0,last_read=0,last_pref=0,first=0,request=0;
    int expected=0,original=0;
    bool blocked=false,checked=false,seenAuto=false;
    int supported=-1,adjustable=-1;
    uint64_t armed=0;
    bool torchSurvey=trial && strstr(args,"torch=3") && strstr(args,"haptic=4");
    pid_t torchPid=0;
    for (;;) @autoreleasepool {
        usleep(250000);
        struct p1_light_sample s={0};size=sizeof(s);
        if (sysctlbyname(P1_LIGHT_CTL,&s,&size,NULL,0) || size!=sizeof(s) || s.version!=1) {
            int err=errno;
            if (!step || !(step%80))printf("P1light: wait=%u errno=%d\n",step,err);
            step++;policy.running=false;
            if (first && err==ENXIO) break;
            if (err==EPERM || (!first && step>720)) return 4;
            continue;
        }
        uint64_t clock=mach_absolute_time(),now=(uint64_t)(clock*tick);
        if (!first) {first=now;printf("P1light: stream=1\n");}
        if (now-first<3000) continue;
        if (torchSurvey && now-first>=32000) {
            char *argv[]={"/redwood/bin/torch_test","state",NULL};
            int status=posix_spawn(&torchPid,argv[0],NULL,NULL,argv,*_NSGetEnviron());
            if (status) torchPid=0;
            printf("P1torch: survey=1 spawn=%d\n",status);
            torchSurvey=false;
        }
        if (torchPid>0) {
            int status=0;
            if (waitpid(torchPid,&status,WNOHANG)==torchPid) {
                printf("P1torch: exited=%u status=%d\n",WIFEXITED(status),WIFEXITED(status)?WEXITSTATUS(status):-1);
                torchPid=0;
            }
        }
        float lux=0;memcpy(&lux,&s.lux_bits,sizeof(lux));
        if (!last_pref || now-last_pref>=2500) {
            if (!client) {
                Class cls=NSClassFromString(@"BrightnessSystemClient");
                if ([cls instancesRespondToSelector:@selector(copyPropertyForKey:)]) client=[[cls alloc] init];
            }
            setting=boolean(client,@"DisplayBrightnessAuto");
            automatic=boolean(client,@"DisplayAutoBrightnessStatus");
            last_pref=now;
        }
        uint64_t display=0;
        int on=token>=0 && !notify_get_state(token,&display) && display<=1?(int)display:-1;
        float rawFactor=factor();
        int visible=milli(rawFactor),slider=milli(current());
        int panel=integer("kern.hakios.brightness");
        bool healthy=s.heartbeat && s.heartbeat<=clock && (clock-s.heartbeat)*tick<=750 &&
            s.light_time && s.light_time<=clock && s.proximity_time && s.proximity_time<=clock &&
            s.light_quality>=2 && s.light_quality<=3 && s.proximity_quality>=2 && s.proximity_quality<=3 &&
            s.sequence && !s.nearby && isfinite(lux) && lux>=0;
        int enabled=setting>=0?setting:automatic;
        if (enabled==1) seenAuto=true;
        bool dsi=integer("kern.hakios.brightness_backend")==2 && integer("kern.hakios.brightness_status")==0;
        if (trial && !checked && now-first>=8500 && healthy && on==1 && dsi && slider>=0 &&
            panel>0 && abs(panel*10-slider)<=20 && enabled>=0) {
            supported=available();adjustable=control();checked=true;
            /* Only the disposable RAM boot has --ram-auto. Ask iOS once.
             * No repeated writes to override a switch turned off later. */
            if (!seenAuto && enabled==0) setAuto(true);
            armed=now;
            printf("P1light: arm=1 supported=%d control=%d preference=%d requested=%d factor_missing=%d\n",
                supported,adjustable,enabled,!seenAuto && enabled==0,rawFactor==-1.f);
        }
        /* A missing BKS factor (-1 on 20F66) is usable in the isolated
         * trial only with live display state and corroborated panel level.
         * An explicitly dimmed/hidden factor never qualifies. */
        bool expose=visible>=950 || (trial && rawFactor==-1.f && abs(panel*10-slider)<=20);
        bool local=trial && checked && !seenAuto && supported==0 && enabled==0 && now-armed>=5500;
        bool ready=healthy && !blocked && on==1 && expose && slider>=0 && dsi &&
            ((enabled==1 && (!trial || checked)) || local);
        if (expected && now-request>=1250) {
            observed=integer("kern.hakios.brightness_panel");last_read=now;
            int actual=milli(current());
            bool move=(expected>original && observed>original) || (expected<original && observed<original);
            int readback=integer("kern.hakios.brightness_feedback");
            if (readback==1 && observed>=1 && move && abs(observed-expected)<=2 && abs(actual-expected*10)<=20) matched++;
            else blocked=true;
            printf("P1light: verify=%u requested=%d prior=%d panel=%d slider=%d matched=%u blocked=%u feedback=%d ms=%llu\n",
                attempts,expected,original,observed,actual,matched,blocked,readback,(unsigned long long)(now-first));
            expected=0;policy.observed=observed;ready=ready && !blocked;
        }
        if (now-last_read>30000 && on==1 && !expected) {
            observed=integer("kern.hakios.brightness_panel");last_read=now;
        }
        if (prev_seq!=s.sequence) updates++;
        if (!last_log || now-last_log>=10000 || prev_near!=(int)s.nearby || prev_enabled!=enabled ||
            prev_on!=on || (prev_seq!=s.sequence && now-last_log>=2000)) {
            printf("P1light: seq=%u lux10=%d near=%u quality=%u proxq=%u heartbeat=%u on=%d factor=%d auto=%d status=%d slider=%d level=%d panel=%d curve=%d ready=%u local=%u ms=%llu\n",
                s.sequence,isfinite(lux) && lux>=0 && lux<1000000?(int)(lux*10+.5f):-1,s.nearby,s.light_quality,
                s.proximity_quality,(unsigned)(s.heartbeat<=clock && (clock-s.heartbeat)*tick<=750),on,visible,setting,
                automatic,slider,panel,observed,p1_light_percent(lux),ready,local,(unsigned long long)(now-first));
            last_log=now;prev_near=(int)s.nearby;prev_enabled=enabled;prev_on=on;
        }
        prev_seq=s.sequence;
        if (expected) continue;
        int next=p1_light_step(&policy,now,lux,panel,ready);
        if (next>=1 && next<=100 && ready && !blocked && panel==integer("kern.hakios.brightness") &&
            integer("kern.hakios.brightness_panel")==panel && integer("kern.hakios.brightness_feedback")==1 &&
            abs(panel*10-slider)<=20 &&
            abs(milli(current())-slider)<10) {
            original=panel;expected=next;attempts++;request=now;
            policy.update=now;policy.observed=next;
            printf("P1light: write=%u from=%d to=%d target=%d ms=%llu lux10=%d\n",attempts,panel,next,policy.target,(unsigned long long)(now-first),(int)(fminf(lux,1000000.f)*10+.5f));
            set((float)next/100.f);
        }
    }
    printf("P1light: end=1 updates=%u requests=%u matched=%u\n",updates,attempts,matched);
    return 0;
}
int main(int argc,char **argv) {
    setvbuf(stdout,NULL,_IONBF,0);
    @autoreleasepool { @try {return light(argc==2 && !strcmp(argv[1],"--ram-auto"));} @catch (NSException *e) {(void)e;puts("P1light: exception=1");return 5;} }
}
