/* Drive the VideoToolbox adapter using real CoreVideo and CoreMedia buffers.
 * Stub only the session's callbacks and the private object storage. */
#include <assert.h>
#include "../src/camera-avc-vt.c"
static void *get(Obj x){return x;}
static int state,frames;
static CMSampleBufferRef saved;
static int dim(CFDictionaryRef d,CFStringRef key) {
    int n=0;
    assert(CFNumberGetValue(CFDictionaryGetValue(d,key),kCFNumberIntType,&n));
    return n;
}
static OSStatus attr(void *session,CFDictionaryRef d) {
    assert(session==&state && !state);
    assert(dim(d,kCVPixelBufferWidthKey)==854 && dim(d,kCVPixelBufferHeightKey)==480);
    assert(dim(d,kCVPixelBufferPixelFormatTypeKey)==kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange);
    state=1;return 0;
}
static OSStatus emitted(void *session,void *source,OSStatus rc,VTEncodeInfoFlags flags,CMSampleBufferRef buf) {
    assert(session==&state && state==1 && source==&frames && !rc && !flags);
    assert(CMSampleBufferDataIsReady(buf) && CMSampleBufferGetNumSamples(buf)==1);
    assert(!CMTimeCompare(CMSampleBufferGetPresentationTimeStamp(buf),CMTimeMake(frames,30)));
    assert(!CMTimeCompare(CMSampleBufferGetDuration(buf),CMTimeMake(1,30)));
    CMVideoFormatDescriptionRef desc=CMSampleBufferGetFormatDescription(buf);
    assert(CMFormatDescriptionGetMediaSubType(desc)==kCMVideoCodecType_H264);
    CMVideoDimensions s=CMVideoFormatDescriptionGetDimensions(desc);
    assert(s.width==854 && s.height==480);
    const uint8_t *ps=NULL;size_t len=0,count=0;int nal=0;
    assert(!CMVideoFormatDescriptionGetH264ParameterSetAtIndex(desc,0,&ps,&len,&count,&nal));
    assert(ps && len>3 && count==2 && nal==4);
    CMBlockBufferRef block=CMSampleBufferGetDataBuffer(buf);
    size_t left=CMBlockBufferGetDataLength(block),pos=0;
    assert(left && left==CMSampleBufferGetSampleSize(buf,0));
    bool idr=false;
    while(left) {
        uint8_t bytes[5]={0};
        assert(left>=sizeof(bytes) && !CMBlockBufferCopyDataBytes(block,pos,sizeof(bytes),bytes));
        uint32_t size=((uint32_t)bytes[0]<<24)|((uint32_t)bytes[1]<<16)|(bytes[2]<<8)|bytes[3];
        assert(size>0 && size<=left-4);
        idr|=(bytes[4]&31)==5;
        pos+=size+4;left-=size+4;
    }
    CFArrayRef attachments=CMSampleBufferGetSampleAttachmentsArray(buf,false);
    assert(attachments && CFArrayGetCount(attachments)==1);
    CFDictionaryRef sample=CFArrayGetValueAtIndex(attachments,0);
    assert(idr==(frames==0 || frames==3));
    assert((CFDictionaryGetValue(sample,kCMSampleAttachmentKey_NotSync)==kCFBooleanTrue)==!idr);
    if(!frames)saved=(CMSampleBufferRef)CFRetain(buf);
    frames++;return 0;
}
int main(void) {
    storage=get;attributes=attr;emit_frame=emitted;
    struct Encoder s={.fps=30,.bitrate=3500000,.interval=60,.realtime=true};
    assert(!pthread_mutex_init(&s.lock,NULL));s.locked_ready=true;
    assert(start_session(&s,&state,(CMVideoDimensions){853,480})==kVTParameterErr);
    assert(!start_session(&s,&state,(CMVideoDimensions){854,480}));
    assert(start_session(&s,&state,(CMVideoDimensions){854,480})==kVTInvalidSessionErr);
    CFTypeRef read=NULL;
    assert(!get_property(&s,PROP(ExpectedFrameRate),NULL,&read));CFRelease(read);
    CFDictionaryRef props=NULL;assert(!supported(&s,&props));CFRelease(props);
    CFNumberRef rate=number(2500000);
    assert(!set_property(&s,PROP(AverageBitRate),rate));
    CVPixelBufferRef image=NULL;
    assert(!CVPixelBufferCreate(NULL,854,480,kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange,NULL,&image));
    const void *k[]={kVTEncodeFrameOptionKey_ForceKeyFrame},*v[]={kCFBooleanTrue};
    CFDictionaryRef force=CFDictionaryCreate(NULL,k,v,1,&kCFTypeDictionaryKeyCallBacks,&kCFTypeDictionaryValueCallBacks);
    VTEncodeInfoFlags flags=42;
    assert(encode_frame(&s,&frames,image,kCMTimeInvalid,CMTimeMake(1,30),NULL,&flags)==kVTParameterErr);
    for(int i=0;i<6;i++) {
        assert(!CVPixelBufferLockBaseAddress(image,0));
        for(int j=0;j<2;j++)
            memset(CVPixelBufferGetBaseAddressOfPlane(image,j),j?128:32+i*20,
                CVPixelBufferGetHeightOfPlane(image,j)*CVPixelBufferGetBytesPerRowOfPlane(image,j));
        assert(!CVPixelBufferUnlockBaseAddress(image,0));
        assert(!encode_frame(&s,&frames,image,CMTimeMake(i,30),CMTimeMake(1,30),i==3?force:NULL,&flags));
        assert(!flags && frames==i+1);
    }
    assert(set_property(&s,PROP(AverageBitRate),rate)==kVTPropertyNotSupportedErr);
    assert(!complete_frames(&s,kCMTimeInvalid));
    assert(!shutdown_encoder(&s) && !shutdown_encoder(&s));
    assert(encode_frame(&s,&frames,image,kCMTimeZero,kCMTimeInvalid,NULL,NULL)==kVTInvalidSessionErr);
    assert(CMSampleBufferGetTotalSampleSize(saved)>0 && CMBlockBufferGetDataLength(CMSampleBufferGetDataBuffer(saved))>0);
    finish(&s);CFRelease(saved);CFRelease(image);CFRelease(force);CFRelease(rate);
    return 0;
}
