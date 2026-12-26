/* Isolated RAM probe. Feed known 420v planes and single-channel glyph masks to
 * the actual iOS EAGL bridge. No camera, screen, network or input is accessed. */
#include <CoreFoundation/CoreFoundation.h>
#include <IOSurface/IOSurfaceRef.h>
#include <objc/message.h>
#include <objc/runtime.h>
#include <stdbool.h>
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "gl-probe-slots.h"
#include <time.h>
#include "gl-span.h"

enum { T=0x0de1, U8=0x1401, R=0x1903, RG=0x8227, R8=0x8229, RG8=0x822b, ALPHA=0x1906,
       FB=0x8d40, ATT=0x8ce0, COMPLETE=0x8cd5, RGBA=0x1908, NEAREST=0x2600,
       TEX0=0x84c0 };
static const char *version;
#ifdef P1_REUSE_GPU
extern int p1_cross_frame(IOSurfaceRef,IOSurfaceRef,unsigned,unsigned,unsigned,unsigned,const uint8_t *);
#define P1_G7_PATH "/redwood/lib/p1.g7.gl.dylib"
#else
#define P1_G7_PATH "/redwood/lib/libhakios.gl.dylib"
#endif
#define REQUIRE(expr) do { if (!(expr)) { fprintf(stderr,"P1reuse: abort build=%s line=%d\n",version,__LINE__); return 2; } } while(0)
static void set_number(CFMutableDictionaryRef d, CFStringRef k, int v) {
    CFNumberRef n=CFNumberCreate(NULL,kCFNumberIntType,&v);
    CFDictionarySetValue(d,k,n);
    CFRelease(n);
}
/* Only these three privately allocated planes are touched. Once glFinish
 * has fenced the last consumer, either a mapped producer or a completed
 * Metal blit changes the last texel without explicitly incrementing seed. */
static IOSurfaceRef create_plane(bool mask,unsigned width,unsigned height) {
    CFMutableDictionaryRef p=CFDictionaryCreateMutable(NULL,0,&kCFTypeDictionaryKeyCallBacks,&kCFTypeDictionaryValueCallBacks);
    set_number(p,kIOSurfaceWidth,width);set_number(p,kIOSurfaceHeight,height);
    set_number(p,kIOSurfacePixelFormat,mask?'L008':'420v');
    if(mask)set_number(p,kIOSurfaceBytesPerElement,1);
    IOSurfaceRef s=IOSurfaceCreate(p);CFRelease(p);return s;
}
static bool locate(IOSurfaceRef s,unsigned plane,unsigned w,unsigned h,unsigned pixel,struct p1_gl_span *out) {
    bool mask=IOSurfaceGetPlaneCount(s)==0;
    if(!mask && (IOSurfaceGetPlaneCount(s)!=2 || plane>1 ||
          IOSurfaceGetWidthOfPlane(s,plane)!=w || IOSurfaceGetHeightOfPlane(s,plane)!=h ||
          IOSurfaceGetBytesPerElementOfPlane(s,plane)!=pixel))return false;
    void *base=IOSurfaceGetBaseAddress(s);
    return p1_gl_span(base,IOSurfaceGetAllocSize(s),mask?base:IOSurfaceGetBaseAddressOfPlane(s,plane),
        mask?IOSurfaceGetBytesPerRow(s):IOSurfaceGetBytesPerRowOfPlane(s,plane),w,h,pixel,out);
}
static uint64_t usec(void) {
    struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);
    return (uint64_t)t.tv_sec*1000000+t.tv_nsec/1000;
}
static uint8_t value(unsigned group,unsigned frame,unsigned channel) {
    return (uint8_t)(31+group*11+frame*19+channel*47);
}
int main(int argc,char **argv) {
    if (argc!=2 || (strcmp(argv[1],"g7") && strcmp(argv[1],"refresh"))) return 2;
    version=argv[1];
    fprintf(stderr,"P1reuse: begin build=%s groups=2 rounds=13\n",version);
    REQUIRE(dlopen("/System/Library/Frameworks/OpenGLES.framework/OpenGLES",RTLD_LAZY|RTLD_LOCAL));
    Class cl=objc_getClass("EAGLContext");
    REQUIRE(cl);
    const char *path=!strcmp(version,"g7")?P1_G7_PATH:"/redwood/lib/p1.refresh.gl.dylib";
    SEL init=sel_registerName("initWithAPI:properties:");
    IMP before=class_getMethodImplementation(cl,init);
    REQUIRE(dlopen(path,RTLD_NOW|RTLD_LOCAL));
    REQUIRE(before!=class_getMethodImplementation(cl,init));
    id obj=((id(*)(Class,SEL))objc_msgSend)(cl,sel_registerName("alloc"));
    obj=((id(*)(id,SEL,unsigned long,id))objc_msgSend)(obj,init,3,nil);
    REQUIRE(obj);
    SEL sel=sel_registerName("texImageIOSurface:target:internalFormat:width:height:format:type:plane:invert:");
    typedef BOOL (*Bind)(id,SEL,IOSurfaceRef,unsigned long,unsigned long,int,int,unsigned long,unsigned long,uint32_t,BOOL);
    Bind bind=(Bind)objc_msgSend;
    void **v=((void **(*)(id,SEL))objc_msgSend)(obj,sel_registerName("getMacroContextPrivate"));
    REQUIRE(v && v[0]);
    const unsigned char *renderer=call_glGetString(v,0x1f01);
    REQUIRE(renderer && !strcmp((const char*)renderer,"FD640"));
    unsigned tex[3]={0},out=0,fbo=0;
    /* The CA dispatch path adds the ES 3 preamble and forwards gl_FragColor
     * through its own fragment output. A second #version is invalid GLSL. */
    const char *vs="void main(){vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2);gl_Position=vec4(2.0*p-1.0,0,1);}";
    const char *fs="precision highp float; uniform sampler2D a;uniform sampler2D b;uniform sampler2D m;"
       "void main(){vec2 p=vec2(1.0);gl_FragColor=vec4(texture2D(a,p).r,texture2D(b,p).rg,texture2D(m,p).a);}";
    unsigned prog=call_glCreateProgram(v);
    for (int k=0;k<2;k++) {
        unsigned sh=call_glCreateShader(v,k?0x8b30:0x8b31);int good=0;
        const char *src=k?fs:vs;
        call_glShaderSource(v,sh,1,&src,NULL);call_glCompileShader(v,sh);
        call_glGetShaderiv(v,sh,0x8b81,&good);REQUIRE(good);
        call_glAttachShader(v,prog,sh);
    }
    int linked=0;call_glLinkProgram(v,prog);call_glGetProgramiv(v,prog,0x8b82,&linked);REQUIRE(linked);
    call_glUseProgram(v,prog);
    for (int i=0;i<3;i++) {
        int loc=call_glGetUniformLocation(v,prog,i==0?"a":i==1?"b":"m");
        REQUIRE(loc>=0);call_glUniform1i(v,loc,i);
    }
    call_glGenTextures(v,1,&out);call_glBindTexture(v,T,out);
    call_glTexImage2D(v,T,0,RGBA,1,1,0,RGBA,U8,NULL);
    call_glGenFramebuffers(v,1,&fbo);call_glBindFramebuffer(v,FB,fbo);
    call_glFramebufferTexture2D(v,FB,ATT,T,out,0);
    REQUIRE(call_glCheckFramebufferStatus(v,FB)==COMPLETE);
    for(unsigned group=0;group<2;group++) {
        const unsigned w=group?1280:128,h=group?720:64;
        const unsigned widths[]={w,w/2,33},heights[]={h,h/2,31};
        IOSurfaceRef yuv=create_plane(false,w,h),mask=create_plane(true,33,31);
        REQUIRE(yuv && mask && IOSurfaceGetPlaneCount(yuv)==2 && !IOSurfaceGetPlaneCount(mask));
        IOSurfaceRef sources[]={yuv,yuv,mask};
        struct p1_gl_span spans[3];
        call_glGenTextures(v,3,tex);
        for(unsigned frame=0;frame<13;frame++) {
            const bool publish=(frame%6==1 || frame%6==2 || !frame);
            const bool rebind=(frame&1)!=0;
            const uint32_t yseed=IOSurfaceGetSeed(yuv),mseed=IOSurfaceGetSeed(mask);
            if(publish) {
                REQUIRE(!IOSurfaceLock(yuv,0,NULL));REQUIRE(!IOSurfaceLock(mask,0,NULL));
            }
            for(unsigned i=0;i<3;i++) {
                unsigned bpp=1+(i==1);
                REQUIRE(locate(sources[i],i==1,widths[i],heights[i],bpp,&spans[i]));
#ifdef P1_REUSE_GPU
                if(!publish)continue; /* No host mapping writes on Metal frames. */
#endif
                if(!frame) {
                    for(unsigned y=0;y<heights[i];y++)
                        memset((uint8_t*)spans[i].base+y*spans[i].stride,127,spans[i].active);
                }
                uint8_t *last=(uint8_t*)spans[i].base+(heights[i]-1)*spans[i].stride+spans[i].active-bpp;
                for(unsigned j=0;j<bpp;j++)last[j]=value(group,frame,(i==2?3:i)+j);
            }
            if(publish) {
                REQUIRE(!IOSurfaceUnlock(mask,0,NULL));REQUIRE(!IOSurfaceUnlock(yuv,0,NULL));
            }
#ifdef P1_REUSE_GPU
            else {
                uint8_t expected[4];
                for(unsigned k=0;k<4;k++)expected[k]=value(group,frame,k);
                REQUIRE(!p1_cross_frame(yuv,mask,group,frame,w,h,expected));
            }
#endif
            const unsigned seed=(IOSurfaceGetSeed(yuv)!=yseed)+2u*(IOSurfaceGetSeed(mask)!=mseed);
            if(!frame)fprintf(stderr,"P1reuse: group=%u w=%u h=%u sy=%zu suv=%zu sm=%zu\n",
                group,w,h,spans[0].stride,spans[1].stride,spans[2].stride);
            uint64_t start=usec();
            if(!frame || rebind)for(unsigned i=0;i<3;i++) {
                call_glActiveTexture(v,TEX0+i);call_glBindTexture(v,T,tex[i]);
                if(frame)continue;
                call_glTexParameteri(v,T,0x2800,NEAREST);call_glTexParameteri(v,T,0x2801,NEAREST);
                call_glTexParameteri(v,T,0x2802,0x812f);call_glTexParameteri(v,T,0x2803,0x812f);
                REQUIRE(bind(obj,sel,sources[i],T,i==0?R8:i==1?RG8:ALPHA,widths[i],heights[i],
                             i==0?R:i==1?RG:ALPHA,U8,i==1,NO));
            }
            call_glViewport(v,0,0,1,1);call_glDrawArrays(v,4,0,3);
            uint8_t got[4]={0};
            call_glReadPixels(v,0,0,1,1,RGBA,U8,got);
            call_glFinish(v);
            uint64_t elapsed=usec()-start;
            unsigned error=call_glGetError(v);
            fprintf(stderr,"P1reuse: group=%u frame=%u locked=%u rebind=%u seed=%u y=%u u=%u v=%u a=%u gl=%u us=%llu\n",
                group,frame,publish,rebind,seed,got[0],got[1],got[2],got[3],error,(unsigned long long)elapsed);
            REQUIRE(!error);
        }
        call_glDeleteTextures(v,3,tex);
        CFRelease(mask);CFRelease(yuv);
    }
    call_glBindFramebuffer(v,FB,0);call_glDeleteFramebuffers(v,1,&fbo);call_glDeleteTextures(v,1,&out);
    ((void(*)(id,SEL))objc_msgSend)(obj,sel_registerName("release"));
    fprintf(stderr,"P1reuse: end build=%s\n",version);
    return 0;
}
