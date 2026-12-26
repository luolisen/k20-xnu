/* 20F66 RAM only. Keep the native compressor and all callbacks. Observe
 * counts, configuration, and errors, without touching pixel or audio data. */
static IMP p1_orig_video,p1_orig_log;
static _Atomic unsigned p1_v_calls,p1_v_done,p1_v_images,p1_v_errors;
static _Atomic unsigned p1_mov_video,p1_mov_audio,p1_mov_other,p1_mov_payload;
static unsigned p1_video_kind(FourCharCode media) {
    if (media==kCMMediaType_Video)return atomic_fetch_add(&p1_mov_video,1)+1;
    if (media==kCMMediaType_Audio)return atomic_fetch_add(&p1_mov_audio,1)+1;
    return atomic_fetch_add(&p1_mov_other,1)+1;
}
static void p1_video_totals(void) {
    say("P1codec: totals us=%llu input=%u returned=%u images=%u errors=%u vide=%u payload=%u soun=%u other=%u\n",
        p1_bw_us(),atomic_load(&p1_v_calls),atomic_load(&p1_v_done),atomic_load(&p1_v_images),
        atomic_load(&p1_v_errors),atomic_load(&p1_mov_video),atomic_load(&p1_mov_payload),
        atomic_load(&p1_mov_audio),atomic_load(&p1_mov_other));
}
static void p1_video_log(id self,SEL sel,int number,id text) {
    uintptr_t pc=(uintptr_t)__builtin_return_address(0)-slide;
    if (pc>=0x1a20eda04UL && pc<0x1a20f02ecUL) {
        unsigned n=atomic_fetch_add(&p1_v_errors,1)+1;
        if(n<=16 || !(n%64))say("P1codec: error n=%u us=%llu code=%d site=%lx\n",
            n,p1_bw_us(),number,(unsigned long)pc);
    }
    ((void(*)(id,SEL,int,id))p1_orig_log)(self,sel,number,text);
}
static int p1_video_number(CFDictionaryRef dict,CFStringRef key) {
    CFTypeRef v=dict?CFDictionaryGetValue(dict,key):NULL;int n=-1;
    if(v && CFGetTypeID(v)==CFNumberGetTypeID())CFNumberGetValue(v,kCFNumberIntType,&n);
    else if(v && CFGetTypeID(v)==CFBooleanGetTypeID())n=CFBooleanGetValue(v);
    return n;
}
static void p1_video_config(id self,unsigned n) {
    Class c=objc_getClass("BWVideoCompressorNode");
    if (!c || object_getClass(self)!=c || class_getInstanceSize(c)<195)return;
    Ivar iv=class_getInstanceVariable(c,"_compressionSettings");
    if (!iv || ivar_getOffset(iv)!=96 || !ivar_getTypeEncoding(iv) || *ivar_getTypeEncoding(iv)!='@')return;
    CFDictionaryRef d=(CFDictionaryRef)object_getIvar(self,iv);
    if(!d || CFGetTypeID(d)!=CFDictionaryGetTypeID())return;
    CFStringRef codec=CFDictionaryGetValue(d,CFSTR("AVVideoCodecKey"));
    CFDictionaryRef spec=CFDictionaryGetValue(d,CFSTR("AVVideoEncoderSpecificationKey"));
    CFDictionaryRef props=CFDictionaryGetValue(d,CFSTR("AVVideoCompressionPropertiesKey"));
    if(spec && CFGetTypeID(spec)!=CFDictionaryGetTypeID())spec=NULL;
    if(props && CFGetTypeID(props)!=CFDictionaryGetTypeID())props=NULL;
    if(codec && CFGetTypeID(codec)!=CFStringGetTypeID())codec=NULL;
    say("P1codec: config n=%u codec=%s width=%d height=%d spec=%ld require=%d enable=%d id=%d props=%ld reorder=%d rate=%d\n",
        n,!codec?"none":CFEqual(codec,CFSTR("hvc1"))?"hvc1":CFEqual(codec,CFSTR("avc1"))?"avc1":"other",
        p1_video_number(d,CFSTR("AVVideoWidthKey")),p1_video_number(d,CFSTR("AVVideoHeightKey")),
        spec?(long)CFDictionaryGetCount(spec):-1L,
        p1_video_number(spec,CFSTR("RequireHardwareAcceleratedVideoEncoder")),
        p1_video_number(spec,CFSTR("EnableHardwareAcceleratedVideoEncoder")),
        spec?!!CFDictionaryGetValue(spec,CFSTR("EncoderID")):-1,props?(long)CFDictionaryGetCount(props):-1L,
        p1_video_number(props,CFSTR("AllowFrameReordering")),p1_video_number(props,CFSTR("AverageBitRate")));
}
static int p1_video_field(id self,const char *name,unsigned offset,bool pointer) {
    Class c=object_getClass(self);
    Ivar v=class_getInstanceVariable(c,name);
    const char *type=v?ivar_getTypeEncoding(v):NULL;
    if(!type || ivar_getOffset(v)!=offset || class_getInstanceSize(c)<offset+(pointer?sizeof(void *):1))return -1;
    unsigned char *base=(unsigned char *)(void *)self+offset;
    if(pointer && *type=='^')return !!__atomic_load_n((uintptr_t *)(void *)base,__ATOMIC_ACQUIRE);
    if(!pointer && (*type=='B' || *type=='c'))return __atomic_load_n(base,__ATOMIC_ACQUIRE);
    return -1;
}
static void p1_video_render(id self,SEL sel,CMSampleBufferRef sample,id input) {
    unsigned n=atomic_fetch_add(&p1_v_calls,1)+1;
    unsigned long long start=p1_bw_us();
    CVImageBufferRef img=sample?CMSampleBufferGetImageBuffer(sample):NULL;
    if(img)atomic_fetch_add(&p1_v_images,1);
    bool note=n<=5 || !(n%30);
    if(note) {
        p1_video_config(self,n);
        CMTime pts=sample?CMSampleBufferGetPresentationTimeStamp(sample):kCMTimeInvalid;
        say("P1codec: input n=%u us=%llu image=%d width=%zu height=%zu format=%08x pts=%lld/%d/%u\n",
            n,start,!!img,img?CVPixelBufferGetWidth(img):0,img?CVPixelBufferGetHeight(img):0,
            img?(unsigned)CVPixelBufferGetPixelFormatType(img):0,(long long)pts.value,pts.timescale,(unsigned)pts.flags);
    }
    ((void(*)(id,SEL,CMSampleBufferRef,id))p1_orig_video)(self,sel,sample,input);
    atomic_fetch_add(&p1_v_done,1);
    unsigned long long us=p1_bw_us()-start;
    if(note || us>=100000)say("P1codec: returned n=%u elapsed=%llu session=%d ready=%d encoded=%d emitted=%d\n",
        n,us,p1_video_field(self,"_compressionSession",120,true),p1_video_field(self,"_didPrepareToEncode",136,false),
        p1_video_field(self,"_encodedFirstVideoBuffer",193,false),p1_video_field(self,"_emittedFirstVideoBuffer",194,false));
}
