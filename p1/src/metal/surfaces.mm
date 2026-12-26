// SPDX-License-Identifier: MIT
// Based on the V24 hardware probe's two padded layouts. Real IOSurfaces,
// repeated CPU/GPU producers, GPU blits and a sentinel on every destination row.
// No global device registration, framebuffer writes or application injection.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <IOSurface/IOSurfaceRef.h>
#include "NativeBridgeMetalFrontend.h"
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <atomic>
#include <limits.h>
#include <unistd.h>
extern "C" void sys_dcache_flush(void *,size_t);

static std::atomic<unsigned> missing{0},commits{0},completed{0},errors{0},notes{0};
// The upstream plugin normally supplies these diagnostics. Count all
// events locally. Keep private paths and process data off the console.
static std::atomic<unsigned> categories[6]={};
static std::atomic<unsigned> baseClass{0},protocolAdopted{0},protocolMissing{0};
extern "C" bool sm2_frontend_log(const char *text) {
    // Exactly the classifications used by V24 harmlessProblem(). Never
    // include free-form diagnostic strings or device paths in the report.
    static const char *prefix[]={"native-metal: no device answer","native-metal: setGPUPriority",
        "native-metal: setBackgroundGPUPriority","native-metal: binary archive refused",
        "native-metal: texture layouts are"};
    unsigned id=0;
    while(id<5 && (!text || strncmp(text,prefix[id],strlen(prefix[id]))))id++;
    if(id==5 && text) {
        constexpr char layout[]="native-metal: _MTLDevice is ";
        if(!strncmp(text,layout,sizeof(layout)-1))baseClass++;
        if(!strcmp(text,"native-metal: MTLTextureImplementation adopted"))protocolAdopted++;
        if(!strcmp(text,"native-metal: MTLTextureImplementation missing") ||
           !strcmp(text,"native-metal: MTLTextureImplementation not adopted"))protocolMissing++;
    }
    categories[id]++;notes++;return true;
}
extern "C" void sm2_gpu_event(unsigned event,bool success) {
    if(!success || event>1)errors++;
    if(event==0)commits++;else if(event==1)completed++;
}
static void unsupported(const char *,const char *) {missing++;}
static uint64_t mono() {
    timespec t={};clock_gettime(CLOCK_MONOTONIC,&t);
    return (uint64_t)t.tv_sec*1000000+t.tv_nsec/1000;
}
static uint64_t published_device() {
    void *kit=dlopen("/System/Library/Frameworks/IOKit.framework/IOKit",RTLD_NOW|RTLD_LOCAL);
    if(!kit)return 0;
    auto match=(void*(*)(const char *))dlsym(kit,"IOServiceMatching");
    auto open=(unsigned(*)(unsigned,void *))dlsym(kit,"IOServiceGetMatchingService");
    auto query=(int(*)(unsigned,uint64_t *))dlsym(kit,"IORegistryEntryGetRegistryEntryID");
    auto drop=(int(*)(unsigned))dlsym(kit,"IOObjectRelease");
    uint64_t rid=0;
    if(match && open && query && drop) {
        void *criteria=match("NativeAdrenoGpuPublished");
        unsigned service=criteria?open(0,criteria):0;
        if(service){if(query(service,&rid))rid=0;drop(service);}
    }
    dlclose(kit);return rid;
}
static uint8_t pixel(unsigned round,unsigned plane,size_t x,size_t y) {
    return (uint8_t)(19+71*plane+5*x+7*y+round*37+(round*x)%31);
}
static IOSurfaceRef makeSurface(bool planar) {
    constexpr size_t w=126,h=62;
    NSDictionary *p=planar?@{@"IOSurfaceWidth":@(w),@"IOSurfaceHeight":@(h),@"IOSurfacePixelFormat":@(0x34323076),
        @"IOSurfaceAllocSize":@24576,@"IOSurfacePlaneInfo":@[
        @{@"IOSurfacePlaneWidth":@(w),@"IOSurfacePlaneHeight":@(h),@"IOSurfacePlaneBytesPerElement":@1,
          @"IOSurfacePlaneBytesPerRow":@192,@"IOSurfacePlaneOffset":@0,@"IOSurfacePlaneSize":@(192*h)},
        @{@"IOSurfacePlaneWidth":@(w/2),@"IOSurfacePlaneHeight":@(h/2),@"IOSurfacePlaneBytesPerElement":@2,
          @"IOSurfacePlaneBytesPerRow":@192,@"IOSurfacePlaneOffset":@16384,@"IOSurfacePlaneSize":@(192*h/2)}]}:
        @{@"IOSurfaceWidth":@73,@"IOSurfaceHeight":@37,@"IOSurfacePixelFormat":@(0x42475241),
          @"IOSurfaceBytesPerElement":@4,@"IOSurfaceBytesPerRow":@320,@"IOSurfaceAllocSize":@12288};
    return IOSurfaceCreate((__bridge CFDictionaryRef)p);
}
static int execute(id<MTLDevice> device,IOSurfaceRef surface,bool planar,bool flush,bool reverse) {
    if(IOSurfaceGetPlaneCount(surface)!=(planar?2u:0u))return 11;
    const size_t planes=planar?2u:1u,alloc=IOSurfaceGetAllocSize(surface);
    const size_t width=planar?126u:73u,height=planar?62u:37u;
    uint8_t *data[2]={};size_t pitch[2]={},rows[2]={},outRow[2]={};
    size_t bytes=planar?126u:73u*4;
    id<MTLCommandQueue> queue=[device newCommandQueue];
    if(!queue)return 12;
    id<MTLTexture> textures[2]={};id<MTLBuffer> buffers[2]={};
    void *base=IOSurfaceGetBaseAddress(surface);
    if(!base || !alloc)return 13;
    for(unsigned i=0;i<planes;i++) {
        data[i]=(uint8_t *)(planar?IOSurfaceGetBaseAddressOfPlane(surface,i):base);
        pitch[i]=planar?IOSurfaceGetBytesPerRowOfPlane(surface,i):IOSurfaceGetBytesPerRow(surface);
        rows[i]=height>>i;outRow[i]=(bytes+255)&~(size_t)255;
        const uintptr_t offset=(uintptr_t)data[i]-(uintptr_t)base;
        if(!data[i] || pitch[i]!=(planar?192u:320u) || offset!=(i?16384u:0u) ||
            offset>=alloc || rows[i]*pitch[i]>alloc-offset)return 14;
        MTLPixelFormat format=planar?(i?MTLPixelFormatRG8Unorm:MTLPixelFormatR8Unorm):MTLPixelFormatBGRA8Unorm;
        MTLTextureDescriptor *desc=[MTLTextureDescriptor texture2DDescriptorWithPixelFormat:format
            width:width>>i height:rows[i] mipmapped:NO];
        desc.storageMode=MTLStorageModeShared;desc.usage=MTLTextureUsageShaderRead;
        textures[i]=[device newTextureWithDescriptor:desc iosurface:surface plane:i];
        if(!textures[i])return 15;
        buffers[i]=[device newBufferWithLength:outRow[i]*rows[i] options:MTLResourceStorageModeShared];
        if(!buffers[i] || !buffers[i].contents)return 16;
    }
    printf("P1surf: layout=%d flush=%d planes=%zu pitch=%zu allocation=%zu\n",planar,flush,planes,pitch[0],alloc);
    for(unsigned frame=1;frame<=16;frame++)@autoreleasepool {
        if(IOSurfaceLock(surface,0,NULL))return 17;
        for(unsigned i=0;i<planes;i++) {
            auto b=(uint8_t *)buffers[i].contents;
            memset(b,0xcc,outRow[i]*rows[i]);
            for(size_t y=0;y<rows[i];y++) {
                uint8_t *line=data[i]+y*pitch[i];
                memset(line,0xa5,pitch[i]);
                uint8_t *input=reverse?b+y*outRow[i]:line;
                for(size_t x=0;x<bytes;x++)input[x]=pixel(frame,i,x,y);
            }
            if(flush)sys_dcache_flush(buffers[i].contents,outRow[i]*rows[i]);
        }
        if(flush)sys_dcache_flush(base,alloc);
        if(IOSurfaceUnlock(surface,0,NULL))return 18;
        uint32_t seed=IOSurfaceGetSeed(surface);
        uint64_t t=mono();
        id<MTLCommandBuffer> cmd=[queue commandBuffer];
        id<MTLBlitCommandEncoder> blit=[cmd blitCommandEncoder];
        if(!cmd || !blit)return 19;
        for(unsigned i=0;i<planes;i++) {
            if(reverse)[blit copyFromBuffer:buffers[i] sourceOffset:0 sourceBytesPerRow:outRow[i]
                sourceBytesPerImage:outRow[i]*rows[i] sourceSize:MTLSizeMake(width>>i,rows[i],1)
                toTexture:textures[i] destinationSlice:0 destinationLevel:0 destinationOrigin:MTLOriginMake(0,0,0)];
            else [blit copyFromTexture:textures[i] sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0,0,0)
                sourceSize:MTLSizeMake(width>>i,rows[i],1) toBuffer:buffers[i] destinationOffset:0
                destinationBytesPerRow:outRow[i] destinationBytesPerImage:outRow[i]*rows[i]];
        }
        [blit endEncoding];[cmd commit];[cmd waitUntilCompleted];
        if(cmd.status!=MTLCommandBufferStatusCompleted)return 20;
        uint64_t usec=mono()-t;
        unsigned bad[2]={},stale=0,guard=0,checked=0;
        uint32_t digest=2166136261u;
        bool advanced=IOSurfaceGetSeed(surface)!=seed;
        if(reverse && IOSurfaceLock(surface,kIOSurfaceLockReadOnly,NULL))return 23;
        if(reverse && flush)sys_dcache_flush(base,alloc);
        for(unsigned i=0;i<planes;i++) {
            if(!reverse && flush)sys_dcache_flush(buffers[i].contents,outRow[i]*rows[i]);
            const uint8_t *b=reverse?data[i]:(const uint8_t *)buffers[i].contents;
            const size_t stride=reverse?pitch[i]:outRow[i];
            for(size_t y=0;y<rows[i];y++) {
                for(size_t x=0;x<bytes;x++) {
                    uint8_t value=b[stride*y+x];checked++;
                    digest=(digest^value)*16777619;
                    if(value!=pixel(frame,i,x,y)){bad[i]++;stale+=frame>1&&value==pixel(frame-1,i,x,y);}
                }
                for(size_t x=bytes;x<stride;x++)guard+=b[stride*y+x]!=(reverse?0xa5:0xcc);
            }
        }
        if(reverse && IOSurfaceUnlock(surface,kIOSurfaceLockReadOnly,NULL))return 24;
        printf("P1surf: layout=%d flush=%d frame=%u checked=%u bad0=%u bad1=%u stale=%u guard=%u hash=%u wait_us=%llu advanced=%u\n",
            planar,flush,frame,checked,bad[0],bad[1],stale,guard,digest,(unsigned long long)usec,(unsigned)advanced);
        fflush(stdout);
        if(bad[0]||bad[1]||guard)return 21;
    }
    return 0;
}
extern "C" int p1_surface_api(const char *loader,const char *cache) {
    @autoreleasepool {
        uint64_t registry=published_device();
        printf("P1surf: begin=1 published=%d\n",registry!=0);fflush(stdout);
        id<MTLDevice> device=nil;
        @try {
            if(registry)device=native_bridge_metal_open(loader,cache,registry,unsupported);
        } @catch(NSException *) {device=nil;}
        bool ready=device && device.registryID==registry;
        printf("P1surf: device=%d identity=%d\n",device!=nil,ready);fflush(stdout);
        const unsigned setupNotes=notes;
        unsigned passed=0;
        printf("P1surf: directions=2\n");
        if(ready)for(int reverse=0;reverse<=1;reverse++)for(int flush=1;flush>=0;--flush)for(unsigned planar=0;planar<=1;planar++)@autoreleasepool {
            printf("P1surf: reverse=%d\n",reverse);
            IOSurfaceRef surface=makeSurface(planar);
            int result=10;
            if(surface) {
                @try {result=execute(device,surface,planar,flush,reverse);}
                @catch(NSException *) {result=22;}
                CFRelease(surface);
            }
            printf("P1surf: layout=%u flush=%d result=%d\n",planar,flush,result);fflush(stdout);
            if(!result)passed++;
        }
        for(unsigned tries=0;tries<200 && commits!=completed;++tries)usleep(5000);
        char detail[384]={};uint64_t problems=ready?native_bridge_metal_first_problem(detail,sizeof(detail)):0;
        printf("P1surf: unanswered=%u priority=%u background=%u binary=%u layouts=%u other=%u detail=%u\n",
            categories[0].load(),categories[1].load(),categories[2].load(),categories[3].load(),
            categories[4].load(),categories[5].load(),(unsigned)(detail[0]!=0));
        printf("P1surf: device_layout=%u texture_adopted=%u texture_missing=%u\n",
            baseClass.load(),protocolAdopted.load(),protocolMissing.load());
        printf("P1surf: commits=%u completed=%u errors=%u setup_notes=%u runtime_notes=%u\n",
          commits.load(),completed.load(),errors.load(),setupNotes,notes.load()-setupNotes);
        int code=(passed==8 && !missing && !errors && commits==128 && completed==128)?0:5;
        printf("P1surf: passed=%u missing=%u problems=%llu code=%d\n",passed,missing.load(),(unsigned long long)problems,code);
        fflush(stdout);return code;
    }
}
#ifdef P1_REUSE_GPU
#include "cross.inc"
#endif
