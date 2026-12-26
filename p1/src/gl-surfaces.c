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

enum { T=0x0de1, U8=0x1401, R=0x1903, RG=0x8227, R8=0x8229, RG8=0x822b, ALPHA=0x1906,
       FB=0x8d40, ATT=0x8ce0, COMPLETE=0x8cd5, RGBA=0x1908, NEAREST=0x2600,
       TEX0=0x84c0, N=144, BINDINGS=3*N };
static const char *version;
#define REQUIRE(expr) do { if (!(expr)) { fprintf(stderr,"P1tile: abort build=%s line=%d\n",version,__LINE__); return 2; } } while(0)
static void set_number(CFMutableDictionaryRef d, CFStringRef k, int v) {
    CFNumberRef n=CFNumberCreate(NULL,kCFNumberIntType,&v);
    CFDictionarySetValue(d,k,n);
    CFRelease(n);
}
static IOSurfaceRef make_surface(bool mask, unsigned n) {
    CFMutableDictionaryRef p=CFDictionaryCreateMutable(NULL,0,&kCFTypeDictionaryKeyCallBacks,&kCFTypeDictionaryValueCallBacks);
    set_number(p,kIOSurfaceWidth,32);set_number(p,kIOSurfaceHeight,32);
    set_number(p,kIOSurfacePixelFormat,mask?'L008':'420v');
    if (mask) set_number(p,kIOSurfaceBytesPerElement,1);
    IOSurfaceRef s=IOSurfaceCreate(p);
    CFRelease(p);
    if (!s) return NULL;
    if (IOSurfaceGetPlaneCount(s)!=(mask?0u:2u) || IOSurfaceLock(s,0,NULL)!=0) {
        CFRelease(s);return NULL;
    }
    bool ok=true;
    for (int i=0;i<(mask?1:2);i++) {
        uint8_t *base=mask?IOSurfaceGetBaseAddress(s):IOSurfaceGetBaseAddressOfPlane(s,i);
        size_t stride=mask?IOSurfaceGetBytesPerRow(s):IOSurfaceGetBytesPerRowOfPlane(s,i);
        if (!base||stride<32||(!mask&&(IOSurfaceGetHeightOfPlane(s,i)!=(size_t)(32>>i)
           || IOSurfaceGetWidthOfPlane(s,i)!=(size_t)(32>>i)))) {ok=false;break;}
        for (unsigned y=0;y<(32u>>i);y++) for (unsigned x=0;x<32;x++)
            base[y*stride+x]=mask?(uint8_t)(255-n):i?(uint8_t)(x%2?200-n:56+n):(uint8_t)(17+n);
    }
    if (IOSurfaceUnlock(s,0,NULL)!=0 || !ok) {CFRelease(s);return NULL;}
    return s;
}

int main(int argc,char **argv) {
    if (argc!=2 || (strcmp(argv[1],"original") && strcmp(argv[1],"candidate"))) return 2;
    version=argv[1];
    fprintf(stderr,"P1tile: begin build=%s requested=%d\n",version,BINDINGS);
    REQUIRE(dlopen("/System/Library/Frameworks/OpenGLES.framework/OpenGLES",RTLD_LAZY|RTLD_LOCAL));
    Class cl=objc_getClass("EAGLContext");
    REQUIRE(cl);
    const char *path=!strcmp(version,"original")?"/redwood/lib/p1.original.gl.dylib":"/redwood/lib/libhakios.gl.dylib";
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
    unsigned tex[BINDINGS]={0},out=0,fbo=0;
    /* The CA dispatch path adds the ES 3 preamble and forwards gl_FragColor
     * through its own fragment output. A second #version is invalid GLSL. */
    const char *vs="void main(){vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2);gl_Position=vec4(2.0*p-1.0,0,1);}";
    const char *fs="precision highp float; uniform sampler2D a;uniform sampler2D b;uniform sampler2D m;"
       "void main(){vec2 p=vec2(.5);gl_FragColor=vec4(texture2D(a,p).r,texture2D(b,p).rg,texture2D(m,p).a);}";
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
    call_glTexImage2D(v,T,0,RGBA,N,1,0,RGBA,U8,NULL);
    call_glGenFramebuffers(v,1,&fbo);call_glBindFramebuffer(v,FB,fbo);
    call_glFramebufferTexture2D(v,FB,ATT,T,out,0);
    REQUIRE(call_glCheckFramebufferStatus(v,FB)==COMPLETE);
    for (unsigned pass=0;pass<3;pass++) {
        call_glGenTextures(v,BINDINGS,tex);
        unsigned accepted=0,first=0,reject[3]={0},miss[3]={0},bad=0,full=0;
        for (unsigned i=0;i<N;i++) {
            unsigned n=(i+pass*37)%N;
            IOSurfaceRef s=make_surface(false,n),m=make_surface(true,n);
            REQUIRE(s);
            REQUIRE(m);
            for (unsigned j=0;j<3;j++) {
                unsigned idx=3*i+j;
                call_glBindTexture(v,T,tex[idx]);
                call_glTexParameteri(v,T,0x2800,NEAREST);
                call_glTexParameteri(v,T,0x2801,NEAREST);
                int side=j==1?16:32;
                BOOL ok=bind(obj,sel,j==2?m:s,T,j==0?R8:j==1?RG8:ALPHA,side,side,
                             j==0?R:j==1?RG:ALPHA,U8,j==1,NO);
                if (ok) accepted++;
                else {if(!first) first=idx+1;reject[j]++;}
            }
            CFRelease(s);CFRelease(m);
        }
        for(unsigned i=0;i<N;i++) {
            for (unsigned j=0;j<3;j++) {
                call_glActiveTexture(v,TEX0+j);call_glBindTexture(v,T,tex[3*i+j]);
            }
            call_glViewport(v,i,0,1,1);call_glDrawArrays(v,4,0,3);
        }
        uint8_t px[N][4];memset(px,0,sizeof(px));
        call_glReadPixels(v,0,0,N,1,RGBA,U8,px);
        call_glFinish(v);
        for (unsigned i=0;i<N;i++) {
            unsigned n=(i+pass*37)%N;
            bool y=px[i][0]!=17+n,uv=px[i][1]!=56+n || px[i][2]!=200-n,a=px[i][3]!=255-n;
            miss[0]+=y;miss[1]+=uv;miss[2]+=a;
            bad+=y||uv||a;full+=!y&&!uv&&!a;
            if ((y||uv||a) && bad==1)
                fprintf(stderr,"P1tile: mismatch build=%s pass=%u index=%u sample=%u/%u/%u/%u\n",
                        version,pass,i,px[i][0],px[i][1],px[i][2],px[i][3]);
        }
        unsigned errors=call_glGetError(v);
        fprintf(stderr,"P1tile: build=%s pass=%u renderer=FD640 accepted=%u first_reject=%u rejected=%u/%u/%u verified=%u bad=%u mismatch=%u/%u/%u gl=%u\n",
            version,pass,accepted,first,reject[0],reject[1],reject[2],full,bad,miss[0],miss[1],miss[2],errors);
        /* Visit the whole array in a different order on each pass, including holes. */
        for (unsigned i=0;i<BINDINGS;i++) {
            unsigned at=(i*37+pass)%BINDINGS;
            call_glDeleteTextures(v,1,tex+at);
        }
        call_glActiveTexture(v,TEX0);
    }
    call_glBindFramebuffer(v,FB,0);call_glDeleteFramebuffers(v,1,&fbo);call_glDeleteTextures(v,1,&out);
    ((void(*)(id,SEL))objc_msgSend)(obj,sel_registerName("release"));
    fprintf(stderr,"P1tile: end build=%s\n",version);
    return 0;
}
