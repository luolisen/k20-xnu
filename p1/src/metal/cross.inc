// SPDX-License-Identifier: MIT
// A real Metal writer for the same retained 420v and L008 allocations used by
// gl-reuse. No IOSurface write lock, manual seed update or CPU repair here.
// A read-only mapping validates every active byte after command completion.
extern "C" int p1_reuse(int,char **);
static id<MTLDevice> crossDevice;
static id<MTLCommandQueue> crossQueue;
static id<MTLTexture> crossTexture[3];
static id<MTLBuffer> crossBuffer[3];
static unsigned crossGroup=UINT_MAX;

static int crossWrite(IOSurfaceRef yuv,IOSurfaceRef mask,unsigned group,unsigned frame,
                      unsigned w,unsigned h,const uint8_t *expected) {
    const size_t widths[]={w,w/2,33},rows[]={h,h/2,31},bpp[]={1,2,1};
    IOSurfaceRef surfaces[]={yuv,yuv,mask};
    size_t pitch[3]={};
    if(group>1 || (group==0?(w!=128 || h!=64):(w!=1280 || h!=720)))return 31;
    for(unsigned i=0;i<3;i++) {
        const size_t bytes=widths[i]*bpp[i];
        pitch[i]=(bytes+255)&~size_t(255);
        if(group!=crossGroup) {
            auto desc=[MTLTextureDescriptor texture2DDescriptorWithPixelFormat:
                (i==1?MTLPixelFormatRG8Unorm:MTLPixelFormatR8Unorm) width:widths[i] height:rows[i] mipmapped:NO];
            desc.storageMode=MTLStorageModeShared;
            desc.usage=MTLTextureUsageShaderRead;
            crossTexture[i]=[crossDevice newTextureWithDescriptor:desc iosurface:surfaces[i] plane:i==1];
            if(!crossTexture[i])return 32+i;
            crossBuffer[i]=[crossDevice newBufferWithLength:pitch[i]*rows[i] options:MTLResourceStorageModeShared];
            if(!crossBuffer[i] || !crossBuffer[i].contents)return 35+i;
        }
        // Upload through a separate MTLBuffer. Exactly the final texel changes.
        auto p=static_cast<uint8_t *>(crossBuffer[i].contents);
        memset(p,127,pitch[i]*rows[i]);
        memcpy(p+(rows[i]-1)*pitch[i]+bytes-bpp[i],expected+(i==2?3:i),bpp[i]);
    }
    crossGroup=group;
    uint32_t ys=IOSurfaceGetSeed(yuv),ms=IOSurfaceGetSeed(mask);
    uint64_t then=mono();
    auto cmd=[crossQueue commandBuffer];
    auto enc=[cmd blitCommandEncoder];
    if(!cmd || !enc)return 38;
    for(unsigned i=0;i<3;i++) {
        [enc copyFromBuffer:crossBuffer[i] sourceOffset:0 sourceBytesPerRow:pitch[i]
            sourceBytesPerImage:pitch[i]*rows[i] sourceSize:MTLSizeMake(widths[i],rows[i],1)
            toTexture:crossTexture[i] destinationSlice:0 destinationLevel:0 destinationOrigin:MTLOriginMake(0,0,0)];
    }
    [enc endEncoding];[cmd commit];[cmd waitUntilCompleted];
    uint64_t elapsed=mono()-then;
    if(cmd.status!=MTLCommandBufferStatusCompleted)return 39;
    unsigned advanced=(IOSurfaceGetSeed(yuv)!=ys)+2u*(IOSurfaceGetSeed(mask)!=ms);
    unsigned bad[3]={},checked=0;
    for(unsigned i=0;i<3;i++) {
        IOSurfaceRef surf=surfaces[i];
        if(IOSurfaceLock(surf,kIOSurfaceLockReadOnly,NULL))return 40;
        auto p=static_cast<const uint8_t *>(i<2?IOSurfaceGetBaseAddressOfPlane(surf,i):IOSurfaceGetBaseAddress(surf));
        size_t stride=i<2?IOSurfaceGetBytesPerRowOfPlane(surf,i):IOSurfaceGetBytesPerRow(surf);
        // Cross-check offsets independently of the GLES client.
        uintptr_t start=(uintptr_t)IOSurfaceGetBaseAddress(surf),off=(uintptr_t)p-start;
        size_t len=IOSurfaceGetAllocSize(surf),bytes=widths[i]*bpp[i];
        bool valid=start && p && off<len && bytes<=stride && rows[i]-1<=(len-off)/stride &&
                   bytes<=len-off-(rows[i]-1)*stride;
        if(valid)for(size_t y=0;y<rows[i];y++) {
            for(size_t x=0;x<bytes;x++) {
                uint8_t ref=127;
                if(y+1==rows[i] && x>=bytes-bpp[i])ref=expected[(i==2?3:i)+x-(bytes-bpp[i])];
                bad[i]+=p[y*stride+x]!=ref;checked++;
            }
        }
        if(IOSurfaceUnlock(surf,kIOSurfaceLockReadOnly,NULL) || !valid)return 41;
    }
    fprintf(stderr,"P1cross: group=%u frame=%u checked=%u badY=%u badUV=%u badA=%u advanced=%u wait_us=%llu\n",
        group,frame,checked,bad[0],bad[1],bad[2],advanced,(unsigned long long)elapsed);
    return (bad[0]||bad[1]||bad[2])?42:0;
}
extern "C" int p1_cross_frame(IOSurfaceRef yuv,IOSurfaceRef mask,unsigned group,unsigned frame,
                              unsigned w,unsigned h,const uint8_t *expected) {
    @autoreleasepool {
        int code=43;
        @try { code=crossWrite(yuv,mask,group,frame,w,h,expected); }
        @catch(NSException *) {code=44;}
        if(code)fprintf(stderr,"P1cross: abort group=%u frame=%u code=%d\n",group,frame,code);
        return code;
    }
}
extern "C" int p1_cross_main(int argc,char **argv) {
    @autoreleasepool {
        uint64_t registry=published_device();
        @try {
            if(registry)crossDevice=native_bridge_metal_open("/redwood/lib/libvulkan_freedreno.dylib",
                                                             "/tmp/p1-m2v-cache",registry,unsupported);
            if(crossDevice && crossDevice.registryID==registry)crossQueue=[crossDevice newCommandQueue];
        } @catch(NSException *) {crossQueue=nil;}
        fprintf(stderr,"P1cross: published=%u identity=%u queue=%u\n",(unsigned)(registry!=0),
                (unsigned)(crossDevice && crossDevice.registryID==registry),(unsigned)(crossQueue!=nil));
        unsigned setup=notes;
        int result=crossQueue?p1_reuse(argc,argv):45;
        for(unsigned i=0;i<200 && commits!=completed;i++)usleep(5000);
        for(unsigned i=0;i<3;i++){crossTexture[i]=nil;crossBuffer[i]=nil;}
        crossQueue=nil;crossDevice=nil;
        if(!result && (commits!=16 || completed!=16 || errors || missing))result=46;
        fprintf(stderr,"P1cross: commits=%u completed=%u errors=%u missing=%u setup=%u runtime=%u code=%d\n",
            commits.load(),completed.load(),errors.load(),missing.load(),setup,notes.load()-setup,result);
        return result;
    }
}
