/* Only the single automated RAM recording, after the graph closes. No
 * sample export. Refuse user take-over, links, partial and changed files. */
#import <Foundation/Foundation.h>
#import <AVFoundation/AVFoundation.h>
#import <CoreVideo/CoreVideo.h>
#define P1_DECODE_ONLY 1
#include "cam-files.c"
static bool untouched(void) {
    int taken=-1;size_t len=sizeof(taken);
    return !sysctlbyname("kern.hakios.p1_ui_taken",&taken,&len,NULL,0) && len==sizeof(taken) && !taken;
}
static bool same(struct stat *a,struct stat *b) {
    return S_ISREG(b->st_mode) && a->st_dev==b->st_dev && a->st_ino==b->st_ino &&
           a->st_size==b->st_size && a->st_mtimespec.tv_sec==b->st_mtimespec.tv_sec &&
           a->st_mtimespec.tv_nsec==b->st_mtimespec.tv_nsec;
}
#if P1_AV_CAMERA
#import <AudioToolbox/AudioToolbox.h>
/* Independently reopen the same finalized asset. No sample/file export.
 * The movie timescale and the HAL input rate can differ (AAC resampling). */
static bool audio_readback(AVURLAsset *asset,int fd,const char *path,struct stat *st,
                           uint32_t packets,CMTime videoFirst) {
    NSArray *tracks=[asset tracksWithMediaType:AVMediaTypeAudio];
    if(tracks.count!=1 || !packets || !untouched())return false;
    NSError *err=nil;
    AVAssetReader *r=[[[AVAssetReader alloc] initWithAsset:asset error:&err] autorelease];
    NSDictionary *settings=@{AVFormatIDKey:@(kAudioFormatLinearPCM),AVLinearPCMBitDepthKey:@16,
        AVLinearPCMIsFloatKey:@NO,AVLinearPCMIsBigEndianKey:@NO,AVLinearPCMIsNonInterleaved:@NO};
    AVAssetReaderTrackOutput *o=[AVAssetReaderTrackOutput assetReaderTrackOutputWithTrack:tracks.firstObject
        outputSettings:settings];
    if(!r || !o || ![r canAddOutput:o])return false;
    [r addOutput:o];
    if(![r startReading]){fprintf(stderr,"P1auddec: start_fail=%ld\n",(long)r.error.code);return false;}
    unsigned rate=0,channels=0,buffers=0,frames=0,nonzero=0,changes=0,peak=0,bad=0,active=0;
    int16_t prev[2]={0};int64_t gap=0,firstNonzero=-1;
    CMTime first=kCMTimeInvalid,until=kCMTimeInvalid;
    while(untouched() && !bad && buffers<4096 && frames<1920000) @autoreleasepool {
        CMSampleBufferRef b=[o copyNextSampleBuffer];if(!b)break;
        CMFormatDescriptionRef fmt=CMSampleBufferGetFormatDescription(b);
        const AudioStreamBasicDescription *a=fmt?CMAudioFormatDescriptionGetStreamBasicDescription(fmt):NULL;
        CMBlockBufferRef block=CMSampleBufferGetDataBuffer(b);
        CMTime pts=CMSampleBufferGetPresentationTimeStamp(b);
        CMItemCount n=CMSampleBufferGetNumSamples(b);
        if(!a || !block || !CMSampleBufferDataIsReady(b) || !CMTIME_IS_NUMERIC(pts) ||
           n<=0 || n>192000 || a->mFormatID!=kAudioFormatLinearPCM || a->mBitsPerChannel!=16 ||
           !(a->mFormatFlags&kAudioFormatFlagIsSignedInteger) ||
           (a->mFormatFlags&(kAudioFormatFlagIsBigEndian|kAudioFormatFlagIsFloat|kAudioFormatFlagIsNonInterleaved)) ||
           (a->mChannelsPerFrame!=1 && a->mChannelsPerFrame!=2) ||
           a->mBytesPerFrame!=2*a->mChannelsPerFrame || (a->mSampleRate!=44100 && a->mSampleRate!=48000) ||
           CMBlockBufferGetDataLength(block)!=(size_t)n*a->mBytesPerFrame ||
           (buffers && (a->mSampleRate!=rate || a->mChannelsPerFrame!=channels))) {
            ++bad;CFRelease(b);break;
        }
        if(!buffers){first=pts;rate=(unsigned)a->mSampleRate;channels=a->mChannelsPerFrame;}
        else {
            CMTime diff=CMTimeSubtract(pts,until);
            if(!CMTIME_IS_NUMERIC(diff)){++bad;CFRelease(b);break;}
            int64_t us=CMTimeConvertScale(diff,1000000,kCMTimeRoundingMethod_Default).value;
            if(us>gap || us< -gap)gap=us<0?-us:us;
        }
        until=CMTimeAdd(pts,CMTimeMake(n,rate));
        unsigned before=nonzero;
        for(unsigned at=0;at<(unsigned)n;) {
            int16_t data[1024];unsigned take=(unsigned)n-at;
            if(take>1024/channels)take=1024/channels;
            if(CMBlockBufferCopyDataBytes(block,2*at*channels,2*take*channels,data)) {++bad;break;}
            for(unsigned j=0;j<take*channels;++j) {
                int v=data[j];unsigned mag=(unsigned)(v<0?-v:v),ch=j%channels;
                if(mag>peak)peak=mag;
                if(v){if(firstNonzero<0)firstNonzero=frames+at+j/channels;++nonzero;}
                if((frames+at+j/channels) && v!=prev[ch])++changes;
                prev[ch]=(int16_t)v;
            }
            at+=take;
        }
        active+=before!=nonzero;frames+=(unsigned)n;++buffers;CFRelease(b);
    }
    struct stat end;
    bool stable=untouched() && !fstat(fd,&end) && same(st,&end) && !lstat(path,&end) && same(st,&end);
    bool complete=r.status==AVAssetReaderStatusCompleted;
    int64_t span=CMTIME_IS_NUMERIC(first)&&CMTIME_IS_NUMERIC(until)?
        CMTimeConvertScale(CMTimeSubtract(until,first),1000000,kCMTimeRoundingMethod_Default).value:-1;
    int64_t offset=CMTIME_IS_NUMERIC(first)&&CMTIME_IS_NUMERIC(videoFirst)?
        CMTimeConvertScale(CMTimeSubtract(first,videoFirst),1000000,kCMTimeRoundingMethod_Default).value:-1;
    bool ok=stable && complete && !bad && span>0 && buffers && frames;
    fprintf(stderr,"P1auddec: buffers=%u packets=%u frames=%u rate=%u channels=%u span_us=%lld offset_us=%lld gap_us=%lld peak=%u nonzero=%u changes=%u active=%u first=%lld bad=%u complete=%d stable=%d error=%ld ok=%d\n",
        buffers,packets,frames,rate,channels,(long long)span,(long long)offset,(long long)gap,peak,
        nonzero,changes,active,(long long)firstNonzero,bad,complete,stable,(long)r.error.code,ok);
    if(!complete)[r cancelReading];
    return ok;
}
#endif
static bool readback(int fd) {
    char path[PATH_MAX]={0};struct stat st,end;struct movie m;
    if(!untouched() || fd<0 || fstat(fd,&st) || !S_ISREG(st.st_mode) || st.st_nlink!=1 ||
       st.st_size<=0 || st.st_size>128*1024*1024 || fcntl(fd,F_GETPATH,path) ||
       strncmp(path,"/private/var/mobile/Media/DCIM/",sizeof("/private/var/mobile/Media/DCIM/")-1) ||
       lstat(path,&end) || !same(&st,&end) || !indexed(fd,st.st_size,&m) || m.vframes>600)return false;
    NSString *name=[NSString stringWithUTF8String:path];
    if(!name)return false;
    AVURLAsset *a=[AVURLAsset URLAssetWithURL:[NSURL fileURLWithPath:name] options:nil];
    NSArray *tracks=[a tracksWithMediaType:AVMediaTypeVideo];
    if(tracks.count!=1)return false;
    AVAssetTrack *track=tracks.firstObject;
    NSError *err=nil;
    AVAssetReader *reader=[[[AVAssetReader alloc] initWithAsset:a error:&err] autorelease];
    NSDictionary *cfg=@{(id)kCVPixelBufferPixelFormatTypeKey:@(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange),
        (id)kCVPixelBufferIOSurfacePropertiesKey:@{}};
    AVAssetReaderTrackOutput *out=[AVAssetReaderTrackOutput assetReaderTrackOutputWithTrack:track outputSettings:cfg];
    out.alwaysCopiesSampleData=NO;
    if(!reader || !out || ![reader canAddOutput:out])return false;
    [reader addOutput:out];
    if(![reader startReading]){fprintf(stderr,"P1decode: start_fail=%ld\n",(long)reader.error.code);return false;}
    CMTime first=kCMTimeInvalid,last=kCMTimeInvalid;
    unsigned count=0,bad=0,w=0,h=0;
    while(count<=m.vframes && untouched()) @autoreleasepool {
        CMSampleBufferRef b=[out copyNextSampleBuffer];
        if(!b)break;
        CVPixelBufferRef pix=CMSampleBufferGetImageBuffer(b);
        CMTime pts=CMSampleBufferGetPresentationTimeStamp(b);
        if(!count && pix){w=(unsigned)CVPixelBufferGetWidth(pix);h=(unsigned)CVPixelBufferGetHeight(pix);first=pts;}
        if(!pix || !w || !h || CVPixelBufferGetWidth(pix)!=w || CVPixelBufferGetHeight(pix)!=h ||
           !CMSampleBufferDataIsReady(b) || CVPixelBufferGetPlaneCount(pix)!=2 ||
           !CMTIME_IS_NUMERIC(pts) || (count && CMTimeCompare(pts,last)<=0))bad++;
        last=pts;count++;CFRelease(b);
        if(bad)break;
    }
    bool stable=!fstat(fd,&end) && same(&st,&end) && !lstat(path,&end) && same(&st,&end);
    bool complete=reader.status==AVAssetReaderStatusCompleted;
    bool ok=stable && untouched() && complete && count==m.vframes && !bad && w && h && count>1;
    int64_t span=(CMTIME_IS_NUMERIC(first) && CMTIME_IS_NUMERIC(last))?
        CMTimeConvertScale(CMTimeSubtract(last,first),1000000,kCMTimeRoundingMethod_Default).value:-1;
    fprintf(stderr,"P1decode: frames=%u expected=%u width=%u height=%u span_us=%lld bad=%u complete=%d stable=%d error=%ld ok=%d\n",
        count,m.vframes,w,h,(long long)span,bad,complete,stable,(long)reader.error.code,ok);
    if(!complete)[reader cancelReading];
#if P1_AV_CAMERA
    if(ok && !audio_readback(a,fd,path,&st,m.asamples,first)) {
        fprintf(stderr,"P1audstatus: unverified\n");
    }
#endif
    return ok;
}
int main(void) {
    @autoreleasepool {
        if(!temporary() || !untouched()){fprintf(stderr,"P1decode: skip profile or owner\n");return 0;}
        const char *base="/private/var/mobile/Media/DCIM";
        struct report r;observe(base,&r);
        if(r.movies!=1 || r.video_index!=1 || r.changed || r.bad || r.zero || r.photos || r.dirs!=1) {
            fprintf(stderr,"P1decode: skip movies=%u indexed=%u errors=%u\n",r.movies,r.video_index,r.bad);return 0;
        }
        DIR *p=opendir(base);if(!p)return 2;
        int fd=-1;unsigned found=0,budget=2048;
        struct dirent *d;
        while(budget && (d=readdir(p))) {
            --budget;if(!numbered(d->d_name))continue;
            int child=openat(dirfd(p),d->d_name,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
            DIR *sub=child<0?NULL:fdopendir(child);
            if(!sub){if(child>=0)close(child);found=2;break;}
            struct dirent *item;
            while(budget && (item=readdir(sub))) {
                --budget;
                const char *ext=strrchr(item->d_name,'.');
                if(!ext || *item->d_name=='.' || strcasecmp(ext,".mov"))continue;
                if(++found==1)fd=openat(child,item->d_name,O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
            }
            closedir(sub);
        }
        closedir(p);
        bool pass=false;
        @try {if(found==1 && budget && fd>=0)pass=readback(fd);}
        @catch(NSException *e){(void)e;fprintf(stderr,"P1decode: exception\n");}
        if(fd>=0)close(fd);
        if(!pass)fprintf(stderr,"P1decode: unverified\n");
        return pass?0:1;
    }
}
