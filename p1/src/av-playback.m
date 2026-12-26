/* Temporary audio image only. No input, file, network, or system volume changes.
 * Create 1.2 seconds of -34 dBFS PCM with soft edges and use Apple's player.
 * Only attempt the built-in speaker, and only in the explicit media trial. */
#import <Foundation/Foundation.h>
#import <AVFoundation/AVFoundation.h>
#include <math.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <sys/sysctl.h>
#include <unistd.h>
#ifdef P1_CORE_TEST
#include "p1-actuator.inc"
#endif
static NSData *fixture(void) {
    enum { rate=48000, frames=57600, ramp=4800 };
    struct __attribute__((packed)) header {
        char riff[4]; uint32_t size; char wave[4],fmt[4]; uint32_t length;
        uint16_t pcm,channels; uint32_t hz,byterate; uint16_t align,bits;
        char data[4]; uint32_t bytes;
    } h={"RIFF",36+frames*2,"WAVE","fmt ",16,1,1,rate,rate*2,2,16,"data",frames*2};
    _Static_assert(sizeof(h)==44,"WAV header");
    NSMutableData *buf=[NSMutableData dataWithLength:sizeof(h)+h.bytes];
    memcpy(buf.mutableBytes,&h,sizeof h);
    int16_t *pcm=(int16_t *)((uint8_t *)buf.mutableBytes+sizeof h);
    for(int k=0;k<frames;k++){
        int edge=k<frames-1-k?k:frames-1-k;
        double gain=edge<ramp?(1.0-cos(M_PI*edge/ramp))*.5:1.0;
        pcm[k]=(int16_t)lrint(650.0*gain*sin(2*M_PI*600*k/rate));
    }
    return buf;
}
static BOOL builtin(AVAudioSession *session) {
    NSArray<AVAudioSessionPortDescription *> *out=session.currentRoute.outputs;
    return out.count==1 && [out.firstObject.portType isEqualToString:AVAudioSessionPortBuiltInSpeaker];
}
int main(void) {
    @autoreleasepool {
        setvbuf(stdout,NULL,_IONBF,0);
        char args[1024]={0};size_t n=sizeof(args)-1;
        if(sysctlbyname("kern.bootargs",args,&n,NULL,0))return 1;
        BOOL enabled=NO;
#ifdef P1_DSP_PAIR
        unsigned pair=0;
#ifdef P1_CORE_TEST
        BOOL native=NO;
#endif
#endif
        for(char *s=strtok(args," ");s;s=strtok(NULL," ")){
            if(!strcmp(s,"sound=4"))enabled=YES;
            if(!strncmp(s,"p1_bus=",7))return 1;
#ifdef P1_DSP_PAIR
            if(!strcmp(s,"p1_slpi=10"))pair|=1;
            if(!strcmp(s,"ufs_write=0"))pair|=2;
            if(!strcmp(s,"sound_below=240"))pair|=4;
            if(!strcmp(s,"sound_gain=0"))pair|=8;
#ifdef P1_CORE_TEST
            if(!strcmp(s,"haptic=9"))native=YES;
#endif
#endif
        }
        if(!enabled)return 0;
#ifdef P1_DSP_PAIR
        if(pair!=15)return 1;
#ifdef P1_CORE_TEST
        if (native) {
            sleep(92);
            run_haptics();
            sleep(13);
        } else sleep(108);
#else
        sleep(108);
#endif
#else
        sleep(48);
#endif
        NSError *err=nil;
        AVAudioSession *session=[AVAudioSession sharedInstance];
        BOOL category=[session setCategory:AVAudioSessionCategoryPlayback withOptions:AVAudioSessionCategoryOptionMixWithOthers error:&err];
        BOOL active=category && [session setActive:YES error:&err];
        printf("K20/P1 playback category=%d active=%d speaker=%d volume_milli=%d err=%ld\n",
             category,active,builtin(session),(int)lrintf(session.outputVolume*1000),(long)err.code);
        if(!active)return 2;
        int rc=3;
        @try {
            if(!builtin(session)||session.outputVolume<=0)return 3;
            AVAudioPlayer *p=[[AVAudioPlayer alloc] initWithData:fixture() error:&err];
            BOOL prepared=[p prepareToPlay];
            BOOL started=prepared && builtin(session) && [p play];
            int pos=0,moving=0;
            for(int i=0;i<45 && started;i++){
                [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.05]];
                if(!builtin(session)){[p stop];break;}
                int now=(int)lrint(p.currentTime*1000);
                if(now>pos){moving++;pos=now;}
                if(!p.playing)break;
            }
            printf("K20/P1 playback prepared=%d started=%d duration_ms=%d progressed_ms=%d advances=%d err=%ld\n",
                prepared,started,(int)lrint(p.duration*1000),pos,moving,(long)err.code);
            rc=(started && pos>=1000 && moving>=3)?0:4;
            [p stop];
        } @catch(NSException *ex) {
            (void)ex;printf("K20/P1 playback exception\n");rc=5;
        } @finally {
            BOOL closed=[session setActive:NO error:&err];
            printf("K20/P1 playback closed=%d rc=%d\n",closed,rc);
        }
        return rc;
    }
}
