/* Only two build-time color charts on the RAM boot image are read.
 * Exercise AVFoundation -> 420v -> IOSurface -> FD640 -> offscreen RGBA.
 * No Photos, web requests, microphone, display contents or user events. */
#import <Foundation/Foundation.h>
#import <AVFoundation/AVFoundation.h>
#import <CoreVideo/CoreVideo.h>
#import <IOSurface/IOSurfaceRef.h>
#import <objc/message.h>
#import <objc/runtime.h>
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <unistd.h>
#include "gl-probe-slots.h"
#include "p1-bars.h"

#define TEST(expr) do {if (!(expr)) {fprintf(stderr,"P1av: fail line=%d clip=%d n=%u\n",__LINE__,clip,n);return 0;}} while (0)
static id context;
static void **v;
static unsigned tgt[2],out,fbo;
static int clip=-1;
static unsigned n;
typedef BOOL (*Bind)(id,SEL,IOSurfaceRef,unsigned long,unsigned long,int,int,unsigned long,unsigned long,uint32_t,BOOL);
static int setup(void) {
    TEST(dlopen("/System/Library/Frameworks/OpenGLES.framework/OpenGLES",RTLD_LAZY|RTLD_LOCAL));
    Class cl=objc_getClass("EAGLContext");TEST(cl);
    SEL init=sel_registerName("initWithAPI:properties:");
    IMP before=class_getMethodImplementation(cl,init);
    TEST(dlopen("/redwood/lib/libhakios.gl.dylib",RTLD_NOW|RTLD_LOCAL));
    TEST(before!=class_getMethodImplementation(cl,init));
    context=((id(*)(Class,SEL))objc_msgSend)(cl,sel_registerName("alloc"));
    context=((id(*)(id,SEL,unsigned long,id))objc_msgSend)(context,init,3,nil);
    TEST(context);
    v=((void **(*)(id,SEL))objc_msgSend)(context,sel_registerName("getMacroContextPrivate"));
    TEST(v && v[0]);
    const unsigned char *r=call_glGetString(v,GL_RENDERER);
    TEST(r && !strcmp((const char*)r,"FD640"));
    const char *vs="void main(){vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2);gl_Position=vec4(2.0*p-1.0,0,1);}";
    const char *fs="precision highp float; uniform sampler2DRect y;uniform sampler2DRect c;"
        "void main(){vec2 p=gl_FragCoord.xy/vec2(8.0,3.0);"
        "gl_FragColor=vec4(texture2DRect(y,p*vec2(textureSize(y,0))).r,"
        "texture2DRect(c,p*vec2(textureSize(c,0))).rg,1.0);}";
    unsigned prog=call_glCreateProgram(v);
    for(int i=0;i<2;i++) {
        unsigned sh=call_glCreateShader(v,i?GL_FRAGMENT_SHADER:GL_VERTEX_SHADER); int ok=0;
        const char *src=i?fs:vs;
        call_glShaderSource(v,sh,1,&src,NULL);call_glCompileShader(v,sh);
        call_glGetShaderiv(v,sh,GL_COMPILE_STATUS,&ok);TEST(ok);
        call_glAttachShader(v,prog,sh);
    }
    int linked=0;call_glLinkProgram(v,prog);call_glGetProgramiv(v,prog,GL_LINK_STATUS,&linked);TEST(linked);
    call_glUseProgram(v,prog);
    for(int i=0;i<2;i++) {
        int k=call_glGetUniformLocation(v,prog,i?"c":"y");TEST(k>=0);call_glUniform1i(v,k,i);
    }
    call_glGenTextures(v,1,&out);call_glBindTexture(v,GL_TEXTURE_2D,out);
    call_glTexImage2D(v,GL_TEXTURE_2D,0,GL_RGBA,8,3,0,GL_RGBA,GL_UNSIGNED_BYTE,NULL);
    call_glGenFramebuffers(v,1,&fbo);call_glBindFramebuffer(v,GL_FRAMEBUFFER,fbo);
    call_glFramebufferTexture2D(v,GL_FRAMEBUFFER,GL_COLOR_ATTACHMENT0,GL_TEXTURE_2D,out,0);
    TEST(call_glCheckFramebufferStatus(v,GL_FRAMEBUFFER)==GL_FRAMEBUFFER_COMPLETE);
    call_glViewport(v,0,0,8,3);TEST(!call_glGetError(v));
    fprintf(stderr,"P1av: renderer=FD640 units=2 offscreen=8x3\n");
    return 1;
}
static int probe(CVPixelBufferRef pb,unsigned w,unsigned h) {
    TEST(pb);
    IOSurfaceRef s=CVPixelBufferGetIOSurface(pb);
    OSType fmt=CVPixelBufferGetPixelFormatType(pb);
    if(!n)fprintf(stderr,"P1av: clip=%d cv=%ux%u pf=%08x planes=%zu surface=%d\n",clip,
        (unsigned)CVPixelBufferGetWidth(pb),(unsigned)CVPixelBufferGetHeight(pb),
        (unsigned)fmt,CVPixelBufferGetPlaneCount(pb),s!=NULL);
    TEST(fmt=='420v' && CVPixelBufferGetPlaneCount(pb)==2 && CVPixelBufferGetWidth(pb)==w &&
         CVPixelBufferGetHeight(pb)==h);
    unsigned cv[3]={0},io[3]={0},gpu[3]={0},diff[3]={0};
    unsigned char pts[3][8][3]={0},pixels[3][8][4]={0};
    TEST(!CVPixelBufferLockBaseAddress(pb,kCVPixelBufferLock_ReadOnly));
    int ok=1;
    for(unsigned j=0;j<2;j++) {
        unsigned width=w>>j,height=h>>j;
        unsigned char *base=CVPixelBufferGetBaseAddressOfPlane(pb,j);
        size_t stride=CVPixelBufferGetBytesPerRowOfPlane(pb,j);
        unsigned char *surface=s&&IOSurfaceGetPlaneCount(s)==2?IOSurfaceGetBaseAddressOfPlane(s,j):NULL;
        size_t pitch=surface?IOSurfaceGetBytesPerRowOfPlane(s,j):0;
        if(!n)fprintf(stderr,"P1av: clip=%d plane=%u stride=%zu pitch=%zu same=%d io=%zux%zu\n",
            clip,j,stride,pitch,base==surface,surface?IOSurfaceGetWidthOfPlane(s,j):0,
            surface?IOSurfaceGetHeightOfPlane(s,j):0);
        if(!base || stride<w || !surface || pitch<w ||
            width!=CVPixelBufferGetWidthOfPlane(pb,j) || height!=CVPixelBufferGetHeightOfPlane(pb,j) ||
            width>IOSurfaceGetWidthOfPlane(s,j) || height>IOSurfaceGetHeightOfPlane(s,j) ||
            IOSurfaceGetBytesPerElementOfPlane(s,j)!=(1u<<j)) {ok=0;break;}
        for(unsigned y=0;y<3;y++)for(unsigned x=0;x<8;x++)for(unsigned k=0;k<(1u<<j);k++) {
            unsigned row=(2*y+1)*height/6,col=((2*x+1)*width/16)*(1u<<j)+k;
            int a=base[row*stride+col],b=surface[row*pitch+col],ref=refbars[(x+n)%8][j+k];
            pts[y][x][j+k]=(uint8_t)a;
            cv[j+k]+=abs(a-ref)>4;io[j+k]+=a!=b;
        }
    }
    TEST(!CVPixelBufferUnlockBaseAddress(pb,kCVPixelBufferLock_ReadOnly));
    TEST(ok);
    SEL sel=sel_registerName("texImageIOSurface:target:internalFormat:width:height:format:type:plane:invert:");
    call_glGenTextures(v,2,tgt);
    for(unsigned j=0;j<2;j++) {
        call_glActiveTexture(v,GL_TEXTURE0+j);call_glBindTexture(v,GL_TEXTURE_2D,tgt[j]);
        call_glTexParameteri(v,GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_NEAREST);
        call_glTexParameteri(v,GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,GL_NEAREST);
        TEST(((Bind)objc_msgSend)(context,sel,s,GL_TEXTURE_2D,j?GL_RG8:GL_R8,w>>j,h>>j,
             j?GL_RG:GL_RED,GL_UNSIGNED_BYTE,j,NO));
    }
    call_glDrawArrays(v,GL_TRIANGLES,0,3);
    call_glReadPixels(v,0,0,8,3,GL_RGBA,GL_UNSIGNED_BYTE,pixels);
    call_glFinish(v);
    for(unsigned y=0;y<3;y++)for(unsigned x=0;x<8;x++)for(unsigned j=0;j<3;j++) {
        int a=pixels[y][x][j];
        gpu[j]+=abs(a-refbars[(x+n)%8][j])>4;
        diff[j]+=abs(a-pts[y][x][j])>1;
    }
    call_glDeleteTextures(v,2,tgt);call_glActiveTexture(v,GL_TEXTURE0);
    unsigned error=call_glGetError(v);
    fprintf(stderr,"P1av: clip=%d n=%u cv=%u/%u/%u io=%u/%u/%u gl=%u/%u/%u diff=%u/%u/%u err=%u\n",
        clip,n,cv[0],cv[1],cv[2],io[0],io[1],io[2],gpu[0],gpu[1],gpu[2],diff[0],diff[1],diff[2],error);
    return 1;
}
static int run_chart(void) {
    NSString *path=clip?@"/redwood/fw/p1-bars-1.mp4":@"/redwood/fw/p1-bars-0.mp4";
    AVURLAsset *asset=[AVURLAsset URLAssetWithURL:[NSURL fileURLWithPath:path] options:nil];
    AVAssetTrack *track=[asset tracksWithMediaType:AVMediaTypeVideo].firstObject;
    TEST(track);
    NSError *error=nil;
    AVAssetReader *reader=[[[AVAssetReader alloc] initWithAsset:asset error:&error] autorelease];
    TEST(reader);
    NSDictionary *settings=@{(id)kCVPixelBufferPixelFormatTypeKey:@(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange),
        (id)kCVPixelBufferIOSurfacePropertiesKey:@{}};
    AVAssetReaderTrackOutput *output=[AVAssetReaderTrackOutput assetReaderTrackOutputWithTrack:track outputSettings:settings];
    output.alwaysCopiesSampleData=NO;TEST([reader canAddOutput:output]);[reader addOutput:output];
    if(![reader startReading]){fprintf(stderr,"P1av: start_fail=%ld\n",(long)reader.error.code);return 0;}
    for(n=0;n<9;n++)@autoreleasepool {
        CMSampleBufferRef sample=[output copyNextSampleBuffer];
        if(!sample)break;
        int ok=n<8 && probe(CMSampleBufferGetImageBuffer(sample),clip?854:640,clip?480:360);
        CFRelease(sample);
        if(!ok){[reader cancelReading];return 0;}
    }
    fprintf(stderr,"P1av: end clip=%d count=%u completed=%d error=%ld\n",clip,n,
        reader.status==AVAssetReaderStatusCompleted,(long)reader.error.code);
    return n==8 && reader.status==AVAssetReaderStatusCompleted;
}
int main(void) {
    @autoreleasepool {
        sleep(55);
        fprintf(stderr,"P1av: begin AVC 420v charts=2\n");
        @try {
            if(!setup())return 2;
            int ok=0;
            for(clip=0;clip<2;clip++)@autoreleasepool {n=0;ok+=run_chart();}
            call_glBindFramebuffer(v,GL_FRAMEBUFFER,0);call_glDeleteFramebuffers(v,1,&fbo);
            call_glDeleteTextures(v,1,&out);[context release];
            fprintf(stderr,"P1av: done completed=%d\n",ok);
            return ok==2?0:3;
        } @catch(NSException *ex) {(void)ex;fprintf(stderr,"P1av: exception clip=%d n=%u\n",clip,n);return 4;}
    }
}
