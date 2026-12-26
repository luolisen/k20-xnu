/* Software AVC encoder for the local 20F66 capture stack. The input
 * picture belongs to VideoToolbox. Encode synchronously, return exactly
 * one length-prefixed copy before reusing Wels' storage. */
#include <CoreFoundation/CoreFoundation.h>
#include <CoreMedia/CoreMedia.h>
#include <CoreVideo/CoreVideo.h>
#include <VideoToolbox/VideoToolbox.h>
#include <dlfcn.h>
#include <mach/mach_time.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "camera-avc.h"
#define LOG(...) dprintf(STDERR_FILENO,"P1avc: " __VA_ARGS__)
typedef void *Obj;
struct Base {
    uint64_t version,bytes;
    void *equal;
    OSStatus (*invalidate)(Obj);
    void (*finalize)(Obj);
    CFStringRef (*describe)(Obj);
    OSStatus (*get)(Obj,CFStringRef,CFAllocatorRef,CFTypeRef *);
    OSStatus (*set)(Obj,CFStringRef,CFTypeRef);
    void *barrier,*protocols,*reserved;
};
struct Video {
    uint64_t version;
    OSStatus (*start)(Obj,void *,CMVideoDimensions);
    OSStatus (*encode)(Obj,void *,CVPixelBufferRef,CMTime,CMTime,CFDictionaryRef,VTEncodeInfoFlags *);
    OSStatus (*complete)(Obj,CMTime);
    OSStatus (*supported)(Obj,CFDictionaryRef *);
    void *reserved[8];
};
struct Table { void *reserved;const struct Base *base;const struct Video *video; };
_Static_assert(sizeof(struct Base)==88 && sizeof(struct Table)==24 && offsetof(struct Video,supported)==32,"20F66 ABI");
static OSStatus (*create_derived)(CFAllocatorRef,const struct Table *,const void *,Obj *);
static void *(*storage)(Obj);
static const void *(*encoder_class)(void);
static OSStatus (*attributes)(void *,CFDictionaryRef);
static OSStatus (*emit_frame)(void *,void *,OSStatus,VTEncodeInfoFlags,CMSampleBufferRef);
struct Encoder {
    pthread_mutex_t lock;
    bool locked_ready,closed;
    int w,h,fps,bitrate,interval;
    bool full,reordering,realtime;
    void *session;
    struct p1_avc *avc;
    CMVideoFormatDescriptionRef format;
    unsigned emitted;
    uint64_t total_us,peak_us;
};
static uint64_t elapsed_us(uint64_t t) {
    mach_timebase_info_data_t tb;
    if(mach_timebase_info(&tb) || !tb.denom)return 0;
    return (uint64_t)((__uint128_t)(mach_absolute_time()-t)*tb.numer/tb.denom/1000);
}
static OSStatus shutdown_encoder(Obj self) {
    struct Encoder *s=storage(self);
    if(!s || !s->locked_ready)return noErr;
    pthread_mutex_lock(&s->lock);
    if(!s->closed) {
        s->closed=true;
        p1_avc_close(s->avc);s->avc=NULL;
        if(s->format){CFRelease(s->format);s->format=NULL;}
        LOG("closed frames=%u total_us=%llu peak_us=%llu\n",s->emitted,
            (unsigned long long)s->total_us,(unsigned long long)s->peak_us);
        s->session=NULL;
    }
    pthread_mutex_unlock(&s->lock);
    return noErr;
}
static void finish(Obj self) {
    struct Encoder *s=storage(self);
    if(s && s->locked_ready) {
        shutdown_encoder(self);
        pthread_mutex_destroy(&s->lock);s->locked_ready=false;
    }
}
static CFStringRef describe(Obj self) {
    (void)self;
    return CFRetain(CFSTR("Raphael OpenH264 AVC encoder"));
}
static CFNumberRef number(int n) {return CFNumberCreate(NULL,kCFNumberIntType,&n);}
#define PROP(k) kVTCompressionPropertyKey_##k
static OSStatus get_property(Obj self,CFStringRef key,CFAllocatorRef allocator,CFTypeRef *out) {
    (void)allocator;
    struct Encoder *s=storage(self);
    if(!s || !key || !out)return kVTParameterErr;
    *out=NULL;
    pthread_mutex_lock(&s->lock);
    if(CFEqual(key,PROP(ExpectedFrameRate)))*out=number(s->fps);
    else if(CFEqual(key,PROP(AverageBitRate)))*out=number(s->bitrate);
    else if(CFEqual(key,PROP(MaxKeyFrameInterval)))*out=number(s->interval);
    else if(CFEqual(key,PROP(AllowFrameReordering)))*out=CFRetain(s->reordering?kCFBooleanTrue:kCFBooleanFalse);
    else if(CFEqual(key,PROP(RealTime)))*out=CFRetain(s->realtime?kCFBooleanTrue:kCFBooleanFalse);
    else if(CFEqual(key,PROP(AllowTemporalCompression)))*out=CFRetain(kCFBooleanTrue);
    else if(CFEqual(key,PROP(ProfileLevel)))*out=CFRetain(kVTProfileLevel_H264_Baseline_AutoLevel);
    pthread_mutex_unlock(&s->lock);
    return *out?noErr:kVTPropertyNotSupportedErr;
}
static OSStatus set_property(Obj self,CFStringRef key,CFTypeRef value) {
    struct Encoder *s=storage(self);
    if(!s || !key || !value)return kVTParameterErr;
    double n=0;
    bool numeric=CFGetTypeID(value)==CFNumberGetTypeID() && CFNumberGetValue(value,kCFNumberDoubleType,&n);
    bool boolean=CFGetTypeID(value)==CFBooleanGetTypeID();
    OSStatus status=kVTPropertyNotSupportedErr;
    pthread_mutex_lock(&s->lock);
    if(s->closed)status=kVTInvalidSessionErr;
    else if(CFEqual(key,PROP(AllowFrameReordering)) && boolean){s->reordering=CFBooleanGetValue(value);status=0;}
    else if(CFEqual(key,PROP(RealTime)) && boolean){s->realtime=CFBooleanGetValue(value);status=0;}
    else if(CFEqual(key,PROP(AllowTemporalCompression)) && value==kCFBooleanTrue)status=0;
    else if(CFEqual(key,PROP(ProfileLevel)) && CFEqual(value,kVTProfileLevel_H264_Baseline_AutoLevel))status=0;
    else if(!s->avc && numeric) {
        if(CFEqual(key,PROP(ExpectedFrameRate)) && n>=1 && n<=60){s->fps=(int)(n+0.5);status=0;}
        else if(CFEqual(key,PROP(AverageBitRate)) && n>=64000 && n<=50000000){s->bitrate=(int)n;status=0;}
        else if(CFEqual(key,PROP(MaxKeyFrameInterval)) && n>=1 && n<=600){s->interval=(int)n;status=0;}
    }
    pthread_mutex_unlock(&s->lock);
    if(status && CFGetTypeID(key)==CFStringGetTypeID()) {
        /* Only a property name (never a value or a frame attachment). */
        char name[96]={0};
        if(CFStringGetCString(key,name,sizeof(name),kCFStringEncodingASCII) && name[0] &&
           !name[strspn(name,"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")])
            LOG("property=%s status=%d\n",name,(int)status);
    }
    return status;
}
static OSStatus supported(Obj self,CFDictionaryRef *out) {
    (void)self;
    if(!out)return kVTParameterErr;
    *out=NULL;
    CFMutableDictionaryRef d=CFDictionaryCreateMutable(NULL,0,&kCFTypeDictionaryKeyCallBacks,&kCFTypeDictionaryValueCallBacks);
    if(!d)return kVTAllocationFailedErr;
    const void *keys[]={kVTPropertyTypeKey,kVTPropertyReadWriteStatusKey};
    const void *fields[]={PROP(ExpectedFrameRate),PROP(AverageBitRate),PROP(MaxKeyFrameInterval),
        PROP(RealTime),PROP(AllowFrameReordering),PROP(AllowTemporalCompression),PROP(ProfileLevel)};
    for(unsigned i=0;i<sizeof(fields)/sizeof(fields[0]);i++) {
        const void *values[]={i<3?kVTPropertyType_Number:i<6?kVTPropertyType_Boolean:kVTPropertyType_Enumeration,
            i<5?kVTPropertyReadWriteStatus_ReadWrite:kVTPropertyReadWriteStatus_ReadOnly};
        CFDictionaryRef desc=CFDictionaryCreate(NULL,keys,values,2,&kCFTypeDictionaryKeyCallBacks,&kCFTypeDictionaryValueCallBacks);
        if(!desc){CFRelease(d);return kVTAllocationFailedErr;}
        CFDictionarySetValue(d,fields[i],desc);CFRelease(desc);
    }
    *out=d;return 0;
}
static OSStatus start_session(Obj self,void *session,CMVideoDimensions dim) {
    struct Encoder *s=storage(self);
    if(!s || !session || dim.width<128 || dim.height<128 || dim.width>1920 || dim.height>1920 ||
       (dim.width|dim.height)&1 || dim.width*dim.height>1920*1080)return kVTParameterErr;
    CFNumberRef w=number(dim.width),h=number(dim.height),fmt=number(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange);
    CFDictionaryRef props=CFDictionaryCreate(NULL,NULL,NULL,0,&kCFTypeDictionaryKeyCallBacks,&kCFTypeDictionaryValueCallBacks);
    const void *keys[]={kCVPixelBufferWidthKey,kCVPixelBufferHeightKey,kCVPixelBufferPixelFormatTypeKey,
                        kCVPixelBufferIOSurfacePropertiesKey};
    const void *values[]={w,h,fmt,props};
    CFDictionaryRef attr=w && h && fmt && props?CFDictionaryCreate(NULL,keys,values,4,
        &kCFTypeDictionaryKeyCallBacks,&kCFTypeDictionaryValueCallBacks):NULL;
    if(w)CFRelease(w);
    if(h)CFRelease(h);
    if(fmt)CFRelease(fmt);
    if(props)CFRelease(props);
    if(!attr)return kVTAllocationFailedErr;
    pthread_mutex_lock(&s->lock);
    OSStatus status=s->closed || s->session?kVTInvalidSessionErr:0;
    if(!status){s->session=session;s->w=dim.width;s->h=dim.height;}
    pthread_mutex_unlock(&s->lock);
    if(!status)status=attributes(session,attr);
    CFRelease(attr);
    LOG("start width=%d height=%d status=%d\n",dim.width,dim.height,(int)status);
    return status;
}
static OSStatus make_sample(struct Encoder *s,const struct p1_access_unit *au,CMTime pts,CMTime duration,CMSampleBufferRef *out) {
    OSStatus rc=0;
    if(au->sync || !s->format) {
        const uint8_t *sets[]={au->sps,au->pps};size_t sizes[]={au->sps_size,au->pps_size};
        CMVideoFormatDescriptionRef format=NULL;
        rc=CMVideoFormatDescriptionCreateFromH264ParameterSets(NULL,2,sets,sizes,4,&format);
        if(rc || !format)return rc?rc:kVTVideoEncoderMalfunctionErr;
        CMVideoDimensions dim=CMVideoFormatDescriptionGetDimensions(format);
        if(dim.width!=s->w || dim.height!=s->h){CFRelease(format);return kVTParameterErr;}
        if(s->format && CFEqual(s->format,format))CFRelease(format);
        else {if(s->format)CFRelease(s->format);s->format=format;}
    }
    CMBlockBufferRef block=NULL;
    rc=CMBlockBufferCreateWithMemoryBlock(NULL,NULL,au->size,kCFAllocatorDefault,NULL,0,au->size,0,&block);
    if(rc || !block)return rc?rc:kVTAllocationFailedErr;
    rc=CMBlockBufferReplaceDataBytes(au->data,block,0,au->size);
    CMSampleTimingInfo timing={duration,pts,pts};
    if(!rc)rc=CMSampleBufferCreateReady(NULL,block,s->format,1,1,&timing,1,&au->size,out);
    CFRelease(block);
    if(rc || !*out)return rc?rc:kVTAllocationFailedErr;
    CFArrayRef array=CMSampleBufferGetSampleAttachmentsArray(*out,true);
    if(!array || CFArrayGetCount(array)!=1){CFRelease(*out);*out=NULL;return kVTAllocationFailedErr;}
    CFMutableDictionaryRef dict=(CFMutableDictionaryRef)CFArrayGetValueAtIndex(array,0);
    if(!au->sync)CFDictionarySetValue(dict,kCMSampleAttachmentKey_NotSync,kCFBooleanTrue);
    CFDictionarySetValue(dict,kCMSampleAttachmentKey_DependsOnOthers,au->sync?kCFBooleanFalse:kCFBooleanTrue);
    return 0;
}
static OSStatus encode_frame(Obj self,void *source,CVPixelBufferRef image,CMTime pts,CMTime duration,
                             CFDictionaryRef options,VTEncodeInfoFlags *flags) {
    struct Encoder *s=storage(self);
    if(flags)*flags=0;
    if(!s || !image || !CMTIME_IS_NUMERIC(pts))return kVTParameterErr;
    uint64_t start=mach_absolute_time();
    pthread_mutex_lock(&s->lock);
    void *session=s->session;
    OSStatus rc=0;
    OSType format=CVPixelBufferGetPixelFormatType(image);
    bool full=format==kCVPixelFormatType_420YpCbCr8BiPlanarFullRange;
    if(!session || s->closed)rc=kVTInvalidSessionErr;
    else if((!full && format!=kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange) || CVPixelBufferGetPlaneCount(image)!=2 ||
       CVPixelBufferGetWidth(image)!=(size_t)s->w || CVPixelBufferGetHeight(image)!=(size_t)s->h ||
       CVPixelBufferGetHeightOfPlane(image,0)<(size_t)s->h || CVPixelBufferGetHeightOfPlane(image,1)<(size_t)s->h/2 ||
       (s->avc && s->full!=full))rc=kVTParameterErr;
    if(!rc && !s->avc) {
        s->full=full;
        s->avc=p1_avc_open(s->w,s->h,s->fps,s->bitrate,s->interval,3,full);
        if(!s->avc)rc=kVTVideoEncoderMalfunctionErr;
        LOG("init fps=%d bitrate=%d interval=%d full=%u status=%d\n",s->fps,s->bitrate,s->interval,full,(int)rc);
    }
    struct p1_access_unit au={0};CMSampleBufferRef sample=NULL;
    if(!rc) {
        bool force=options && CFDictionaryGetValue(options,kVTEncodeFrameOptionKey_ForceKeyFrame)==kCFBooleanTrue;
        int64_t ms=CMTimeConvertScale(pts,1000,kCMTimeRoundingMethod_Default).value;
        rc=CVPixelBufferLockBaseAddress(image,kCVPixelBufferLock_ReadOnly);
        if(!rc) {
            bool ok=p1_avc_encode(s->avc,CVPixelBufferGetBaseAddressOfPlane(image,0),CVPixelBufferGetBytesPerRowOfPlane(image,0),
                CVPixelBufferGetBaseAddressOfPlane(image,1),CVPixelBufferGetBytesPerRowOfPlane(image,1),ms,force,&au);
            rc=CVPixelBufferUnlockBaseAddress(image,kCVPixelBufferLock_ReadOnly);
            if(!ok)rc=kVTVideoEncoderMalfunctionErr;
        }
    }
    if(!rc)rc=make_sample(s,&au,pts,duration,&sample);
    uint64_t dt=elapsed_us(start);
    s->total_us+=dt;if(dt>s->peak_us)s->peak_us=dt;
    unsigned n=s->emitted+1;
    if(!rc)s->emitted=n;
    pthread_mutex_unlock(&s->lock);
    if(!rc)rc=emit_frame(session,source,0,0,sample);
    if(sample)CFRelease(sample);
    if(rc || n<=3 || !(n%30))LOG("frame=%u status=%d us=%llu bytes=%zu key=%u format=%08x\n",
        n,(int)rc,(unsigned long long)dt,au.size,au.sync,(unsigned)format);
    return rc;
}
static OSStatus complete_frames(Obj self,CMTime until) {
    (void)until;
    struct Encoder *s=storage(self);
    if(!s)return kVTInvalidSessionErr;
    pthread_mutex_lock(&s->lock);
    OSStatus rc=s->closed?kVTInvalidSessionErr:0;
    unsigned count=s->emitted;
    pthread_mutex_unlock(&s->lock);
    if(count)LOG("complete frames=%u status=%d\n",count,(int)rc);
    return rc;
}
static const struct Base base={1,sizeof(struct Encoder),NULL,shutdown_encoder,finish,describe,
                               get_property,set_property,NULL,NULL,NULL};
static const struct Video video={3,start_session,encode_frame,complete_frames,supported,{0}};
static const struct Table table={NULL,&base,&video};
static OSStatus create_encoder(OSType codec,CFAllocatorRef allocator,Obj *out) {
    if(!out)return kVTParameterErr;
    *out=NULL;
    if(codec!=kCMVideoCodecType_H264){LOG("refuse codec=%08x\n",(unsigned)codec);return kVTParameterErr;}
    Obj obj=NULL;
    OSStatus rc=create_derived(allocator,&table,encoder_class(),&obj);
    if(!rc && obj) {
        struct Encoder *s=storage(obj);
        if(!s || pthread_mutex_init(&s->lock,NULL))rc=kVTAllocationFailedErr;
        else {s->locked_ready=true;s->fps=30;s->bitrate=8000000;s->interval=60;s->realtime=true;*out=obj;}
    } else if(!rc)rc=kVTAllocationFailedErr;
    if(rc && obj)CFRelease(obj);
    LOG("create status=%d\n",(int)rc);
    return rc;
}
void p1_register_avc(void) {
    void *vt=dlopen("/System/Library/Frameworks/VideoToolbox.framework/VideoToolbox",RTLD_NOW|RTLD_GLOBAL);
    if(!vt){LOG("missing framework\n");return;}
    create_derived=dlsym(RTLD_DEFAULT,"CMDerivedObjectCreate");
    storage=dlsym(RTLD_DEFAULT,"CMBaseObjectGetDerivedStorage");
    encoder_class=dlsym(vt,"VTVideoEncoderGetClassID");
    attributes=dlsym(vt,"VTEncoderSessionSetPixelBufferAttributes");
    emit_frame=dlsym(vt,"VTEncoderSessionEmitEncodedFrame");
    OSStatus (*add)(OSType,CFDictionaryRef,void *)=dlsym(vt,"VTRegisterVideoEncoderWithInfo");
    CFStringRef *id_key=dlsym(vt,"kVTVideoEncoderList_EncoderID");
    CFStringRef *name=dlsym(vt,"kVTVideoEncoderList_EncoderName");
    CFStringRef *hardware=dlsym(vt,"kVTVideoEncoderList_IsHardwareAccelerated");
    if(!create_derived || !storage || !encoder_class || !attributes || !emit_frame || !add || !id_key || !name || !hardware) {
        LOG("refused missing symbols\n");return;
    }
    const void *keys[]={*id_key,*name,*hardware};
    const void *values[]={CFSTR("org.raphael.camera.avc.openh264"),CFSTR("Raphael OpenH264"),kCFBooleanFalse};
    CFDictionaryRef info=CFDictionaryCreate(NULL,keys,values,3,&kCFTypeDictionaryKeyCallBacks,&kCFTypeDictionaryValueCallBacks);
    if(!info){LOG("missing encoder info\n");return;}
    OSStatus rc=add(kCMVideoCodecType_H264,info,create_encoder);
    CFRelease(info);
    LOG("registered status=%d\n",(int)rc);
}
