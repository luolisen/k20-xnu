/* RAM image only. The normal iOS input, audio server, kernel and handset
 * speaker. No microphone samples are printed, sent or written to a file. */
#import <Foundation/Foundation.h>
#import <AVFoundation/AVFoundation.h>
#import <AudioToolbox/AudioToolbox.h>
#include <stdio.h>
#include <sys/sysctl.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "p1-tone.h"

struct test {struct p1_meter m; unsigned active,errors;};
static void receive(void *arg,AudioQueueRef q,AudioQueueBufferRef b,
    const AudioTimeStamp *time,UInt32 packets,const AudioStreamPacketDescription *desc)
{
    (void)time;(void)packets;(void)desc;
    struct test *v=arg;
    if(!__atomic_load_n(&v->active,__ATOMIC_ACQUIRE))return;
    if((b->mAudioDataByteSize&1) || b->mAudioDataByteSize>b->mAudioDataBytesCapacity)v->errors++;
    else p1_meter_push(&v->m,b->mAudioData,b->mAudioDataByteSize/2);
    if(__atomic_load_n(&v->active,__ATOMIC_ACQUIRE) && AudioQueueEnqueueBuffer(q,b,0,NULL))v->errors++;
}
static BOOL builtin(AVAudioSession *s)
{
    AVAudioSessionRouteDescription *r=s.currentRoute;
    return r.inputs.count==1 && r.outputs.count==1 &&
        [r.inputs.firstObject.portType isEqualToString:AVAudioSessionPortBuiltInMic] &&
        [r.outputs.firstObject.portType isEqualToString:AVAudioSessionPortBuiltInSpeaker];
}
static NSData *tone(unsigned pass)
{
    enum { frames=24*P1_BIN };
    struct __attribute__((packed)) {
        char riff[4];uint32_t size;char wave[4],fmt[4];uint32_t length;
        uint16_t pcm,channels;uint32_t hz,byterate;uint16_t align,bits;
        char tag[4];uint32_t bytes;
    } h={"RIFF",36+frames*2,"WAVE","fmt ",16,1,1,P1_RATE,P1_RATE*2,2,16,"data",frames*2};
    _Static_assert(sizeof(h)==44,"PCM fixture");
    NSMutableData *d=[NSMutableData dataWithLength:sizeof(h)+h.bytes];
    memcpy(d.mutableBytes,&h,sizeof h);
    int16_t *samples=(int16_t *)((uint8_t *)d.mutableBytes+sizeof h);
    for(unsigned i=0;i<frames;++i)samples[i]=p1_tone_sample(i,pass);
    return d;
}
static void waitms(unsigned ms)
{
    [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:(double)ms/1000]];
}
static void trial(unsigned pass)
{
    AVAudioSession *s=[AVAudioSession sharedInstance];
    NSError *e=nil;
    BOOL cat=[s setCategory:AVAudioSessionCategoryPlayAndRecord
        withOptions:AVAudioSessionCategoryOptionDefaultToSpeaker error:&e];
    BOOL active=cat && [s setActive:YES error:&e];
    printf("K20/P1 ear pass=%u active=%d builtin=%d rate=%d volume=%d err=%ld\n",
        pass,active,builtin(s),(int)lrint(s.sampleRate),(int)lrint(s.outputVolume*1000),(long)e.code);
    if(!active)return;
    struct test *v=calloc(1,sizeof(*v));
    if(!v){[s setActive:NO error:nil];return;}
    p1_meter_init(&v->m);
    AudioQueueRef q=NULL;
    AVAudioPlayer *player=nil;
    OSStatus status=0,stop=0,dispose=0;
    BOOL started=NO,played=NO;
    unsigned pos=0;
    @try {
        AudioStreamBasicDescription asbd={.mSampleRate=P1_RATE,.mFormatID=kAudioFormatLinearPCM,
            .mFormatFlags=kAudioFormatFlagIsSignedInteger|kAudioFormatFlagIsPacked,
            .mBytesPerPacket=2,.mFramesPerPacket=1,.mBytesPerFrame=2,.mChannelsPerFrame=1,.mBitsPerChannel=16};
        status=AudioQueueNewInput(&asbd,receive,v,NULL,NULL,0,&q);
        for(int i=0;i<4 && !status;++i){
            AudioQueueBufferRef b=NULL;
            status=AudioQueueAllocateBuffer(q,2*P1_BIN,&b);
            if(!status)status=AudioQueueEnqueueBuffer(q,b,0,NULL);
        }
        if(!status){
            __atomic_store_n(&v->active,1,__ATOMIC_RELEASE);
            status=AudioQueueStart(q,NULL);started=!status;
        }
        printf("K20/P1 ear pass=%u input=%d status=%d builtin=%d\n",pass,started,(int)status,builtin(s));
        if(started){
            waitms(2600);
            if(builtin(s) && s.outputVolume>0){
                player=[[AVAudioPlayer alloc] initWithData:tone(pass) error:&e];
                played=[player prepareToPlay] && builtin(s) && [player play];
            }
            for(unsigned i=0;i<44;++i){
                waitms(100);
                if(played && !builtin(s)){[player stop];break;}
                if(player.currentTime*1000>pos)pos=(unsigned)lrint(player.currentTime*1000);
            }
        }
    } @catch(NSException *ex) {
        (void)ex;status=-1;
    } @finally {
        [player stop];
        __atomic_store_n(&v->active,0,__ATOMIC_RELEASE);
        if(q){if(started)stop=AudioQueueStop(q,true);dispose=AudioQueueDispose(q,true);}
        BOOL closed=[s setActive:NO error:&e];
        if(!dispose){
            for(unsigned i=0;i<v->m.count;i+=5){
                unsigned hi=i+5<v->m.count?i+5:v->m.count;
                printf("K20/P1 band pass=%u bin=%u",pass,i);
                for(unsigned j=i;j<hi;++j)printf(" %u/%u/%u/%u",v->m.bins[j].peak,v->m.bins[j].rms,
                    v->m.bins[j].low,v->m.bins[j].high);
                printf("\n");
            }
            printf("K20/P1 ear pass=%u end=%d played=%d ms=%u bins=%u errors=%u stop=%d dispose=%d closed=%d\n",
                pass,(int)status,played,pos,v->m.count,v->errors,(int)stop,(int)dispose,closed);
            free(v);
        }else printf("K20/P1 ear pass=%u dispose_error=%d\n",pass,(int)dispose);
    }
}
int main(void)
{
    @autoreleasepool {
        setvbuf(stdout,NULL,_IONBF,0);
        char args[2048]={0};size_t length=sizeof(args)-1;
        if(sysctlbyname("kern.bootargs",args,&length,NULL,0))return 1;
        unsigned profile=0;
        for(char *p=strtok(args," ");p;p=strtok(NULL," ")){
            if(!strcmp(p,"p1_slim=10"))profile|=1;
            if(!strcmp(p,"sound=4"))profile|=2;
            if(!strcmp(p,"ufs_write=0"))profile|=4;
            if(!strcmp(p,"adsp=1"))profile|=8;
        }
        if(profile!=15)return 0;
        sleep(70);
        trial(1);waitms(2400);trial(2);
    }
    return 0;
}
