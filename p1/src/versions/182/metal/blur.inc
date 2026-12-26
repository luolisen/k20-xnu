// SPDX-License-Identifier: MIT
// 20F66 QuartzCore kernels via NativeMetalObjects. Match the verified shader
// uniforms and the two-pass reference in V24 quartzcore_blur_host.mm.
// Each round changes input pixels while keeping pipelines and textures alive.
#include <float.h>
#include <math.h>
#include <time.h>
#include <stdint.h>
typedef _Float16 p1_half;
static unsigned p1_bits(p1_half value) {
    uint16_t bits;
    memcpy(&bits,&value,sizeof(bits));return bits;
}
struct p1_qc_vertex {float p[4],uv[2],color[4];};
struct __attribute__((aligned(16))) p1_qc_f { float xy[8][2],w[8],divide; uint8_t pad[12]; };
struct __attribute__((aligned(8))) p1_qc_h { float xy[8][2];p1_half w[8],divide;uint8_t pad[6]; };
_Static_assert(sizeof(struct p1_qc_f)==112 && sizeof(struct p1_qc_h)==88,"20F66 uniform ABI");
_Static_assert(sizeof(struct p1_qc_vertex)==40,"QuartzCore vertex stride");
static uint64_t p1_gpu_us(void) {
    struct timespec ts;clock_gettime(CLOCK_MONOTONIC,&ts);
    return (uint64_t)ts.tv_sec*1000000+ts.tv_nsec/1000;
}
static void p1_pattern(p1_half *p,unsigned w,unsigned h,unsigned round) {
    for(unsigned y=0;y<h;y++)for(unsigned x=0;x<w;x++,p+=4) {
        p[0]=(p1_half)(((x+3*round)%7)/7.f);
        p[1]=(p1_half)(((y+round)%5)/5.f);
        p[2]=(p1_half)(x==w/2+round && y==h/2-round);
        p[3]=1;
    }
}
static void p1_stencil(const p1_half *in,p1_half *out,int w,int h,bool vertical) {
    static const unsigned taps[]={1,6,15,20,15,6,1};
    for(int y=0;y<h;y++)for(int x=0;x<w;x++)for(int c=0;c<4;c++) {
        float sum=0;
        for(int k=-3;k<=3;k++) {
            int u=x+(vertical?0:k),v=y+(vertical?k:0);
            u=u<0?0:u>=w?w-1:u;v=v<0?0:v>=h?h-1:v;
            sum+=(float)in[4*(v*w+u)+c]*(float)taps[k+3];
        }
        out[4*(y*w+x)+c]=(p1_half)(sum/64.f);
    }
}
static bool p1_encode(NmbCommandBuffer *cmd,NmbRenderPipeline *state,NmbTexture *src,
                      NmbTexture *dst,NmbSampler *sampler,unsigned w,unsigned h,bool half,bool vertical) {
    // Keep the same UV transform, winding and proportional pixel centers.
    // A single clipped triangle removes the internal edge of the quad.
    static const struct p1_qc_vertex vertices[]={
        {{-1,1,0,1},{0,0},{0}},{{-1,-3,0,1},{0,2},{0}},{{3,1,0,1},{2,0},{0}}};
    static const float identity[]={1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1},uv[]={1,1,0,0};
    struct NmbRenderPassDescriptor pass={0};
    pass.colors[0].texture=dst;
    pass.colors[0].load=MTLLoadActionDontCare;pass.colors[0].store=MTLStoreActionStore;
    pass.width=w;pass.height=h;pass.array_length=pass.samples=1;
    NmbEncoder *e=nmb_render_encoder_new(cmd,&pass);
    if(!e)return false;
    struct p1_qc_f uf={0};struct p1_qc_h uh={0};
    unsigned axis=vertical?1:0;
    float extent=vertical?h:w;
    uf.xy[0][axis]=0.6f/extent;
    uf.xy[1][axis]=(15.f/7.f)/extent;
    uf.w[0]=25.f/64.f;uf.w[1]=7.f/64.f;
    memcpy(uh.xy,uf.xy,sizeof(uh.xy));uh.w[0]=uf.w[0];uh.w[1]=uf.w[1];
    const p1_half hs=1;const float fs=1;
    bool ok=nmb_render_set_pipeline(e,state) &&
        nmb_encoder_set_bytes(e,1,vertices,sizeof(vertices),0) &&
        nmb_encoder_set_bytes(e,1,identity,sizeof(identity),2) &&
        nmb_encoder_set_bytes(e,1,uv,sizeof(uv),3) &&
        nmb_encoder_set_texture(e,2,src,3) && nmb_encoder_set_sampler(e,2,sampler,0) &&
        nmb_encoder_set_bytes(e,2,half?(const void *)&uh:(const void *)&uf,half?sizeof(uh):sizeof(uf),1) &&
        nmb_encoder_set_bytes(e,2,half?(const void *)&hs:(const void *)&fs,half?sizeof(hs):sizeof(fs),6) &&
        nmb_render_draw(e,MTLPrimitiveTypeTriangle,0,sizeof(vertices)/sizeof(vertices[0]),1,0);
    if(!ok){nmb_encoder_discard(e);return false;}
    return nmb_encoder_end(e);
}
static bool p1_blur(NmbDevice *dev,NmbRenderPipeline *state,bool half,unsigned w,unsigned h) {
    printf("P1mesh: half=%u width=%u height=%u vertices=3\n",(unsigned)half,w,h);
    const unsigned n=w*h*4;
    const size_t bytes=n*sizeof(p1_half),pitch=w*8;
    const uint64_t region[]={0,0,0,w,h,1};
    struct NmbTextureDescriptor td={.type=MTLTextureType2D,.format=MTLPixelFormatRGBA16Float,
        .width=w,.height=h,.depth=1,.levels=1,.samples=1,.array_length=1,
        .usage=MTLTextureUsageShaderRead|MTLTextureUsageRenderTarget,.options=MTLResourceStorageModeShared};
    struct NmbSamplerDescriptor sd={.min_filter=MTLSamplerMinMagFilterLinear,
        .mag_filter=MTLSamplerMinMagFilterLinear,.mip_filter=MTLSamplerMipFilterNotMipmapped,
        .s_address=MTLSamplerAddressModeClampToEdge,.t_address=MTLSamplerAddressModeClampToEdge,
        .r_address=MTLSamplerAddressModeClampToEdge,.normalized=1,.max_anisotropy=1,
        .compare=MTLCompareFunctionNever,.lod_max=FLT_MAX};
    NmbTexture *textures[3]={0};NmbCommandBuffer *cmd=NULL;
    NmbSampler *sampler=nmb_sampler_new(dev,&sd);
    NmbQueue *queue=nmb_queue_new(dev);
    p1_half *memory=calloc(4,bytes);
    unsigned rounds=0,stage=1;
    if (!sampler || !queue || !memory)goto cleanup;
    for(int i=0;i<3;i++) if(!(textures[i]=nmb_texture_new(dev,&td)))goto cleanup;
    for(unsigned j=0;j<6;j++) {
        p1_half *a=memory,*b=a+n,*c=b+n,*got=c+n;
        p1_pattern(a,w,h,j);
        p1_stencil(a,b,w,h,false);p1_stencil(b,c,w,h,true);
        uint64_t prior[10]={0},after[10]={0};
        struct NmbShaderCacheStats before={0},final={0};
        stage=2;
        if (!nmb_device_work_stats(dev,prior) || !nmb_device_shader_cache_stats(dev,&before) ||
            !nmb_texture_replace(textures[0],region,0,0,a,pitch,bytes,bytes))goto cleanup;
        stage=3;uint64_t t=p1_gpu_us();
        cmd=nmb_command_buffer_new(queue);
        if (!cmd || !p1_encode(cmd,state,textures[0],textures[1],sampler,w,h,half,false) ||
            !p1_encode(cmd,state,textures[1],textures[2],sampler,w,h,half,true))goto cleanup;
        stage=4;
        if (!nmb_command_buffer_commit(cmd) || nmb_command_buffer_wait(cmd,0)!=0 ||
            nmb_command_buffer_status(cmd)!=MTLCommandBufferStatusCompleted)goto cleanup;
        uint64_t us=p1_gpu_us()-t;
        stage=5;
        unsigned invalid=0,bad=0;float worst=0;
        uint32_t hash=2166136261u;
        for(unsigned k=1;k<=2;k++) {
            memset(got,0xff,bytes);
            if (!nmb_texture_get_bytes(textures[k],got,pitch,bytes,bytes,region,0,0))goto cleanup;
            const p1_half *expected=k==1?b:c;
            // 'a' is no longer used by the GPU. After the first pass, use
            // that storage for a second CPU reference fed the actual first
            // attachment. This separates accumulated from local error.
            const p1_half *local=k==1?b:a;
            float peak=0,step=0;
            unsigned pos=0,faults=0,nonfinite=0;
            for(unsigned i=0;i<n;i++) {
                float value=got[i],error=fabsf(value-(float)expected[i]);
                if(!isfinite(value)){invalid++;nonfinite++;continue;}
                if(error>worst)worst=error;
                if(error>peak){peak=error;pos=i;}
                step=fmaxf(step,fabsf(value-(float)local[i]));
                if(error>0.003f){bad++;faults++;}
            }
            printf("P1tap: half=%u width=%u height=%u round=%u pass=%u x=%u y=%u c=%u got=%u expected=%u local=%u local_ppm=%u bad=%u invalid=%u\n",
                (unsigned)half,w,h,j+1,k,(pos/4)%w,pos/(4*w),pos%4,p1_bits(got[pos]),
                p1_bits(expected[pos]),p1_bits(local[pos]),(unsigned)llroundf(fminf(step,1000.f)*1e6f),faults,nonfinite);
            if (k==1)p1_stencil(got,a,w,h,true);
            const uint8_t *data=(const uint8_t *)got;
            for(size_t i=0;i<bytes;i++)hash=(hash^data[i])*16777619u;
        }
        stage=6;
        if (!nmb_device_work_stats(dev,after) || !nmb_device_shader_cache_stats(dev,&final) ||
            final.rejected || final.read_failures || final.write_failures ||
            final.driver_truncated || final.driver_mismatched)goto cleanup;
        printf("P1blur: half=%u width=%u height=%u round=%u values=%u bad=%u invalid=%u peak_ppm=%u hash=%u wait_us=%llu builds=%llu misses=%llu driver=%llu\n",
          (unsigned)half,w,h,j+1,n*2,bad,invalid,(unsigned)llroundf(fminf(worst,1000.f)*1e6f),hash,
          (unsigned long long)us,(unsigned long long)(after[0]-prior[0]),(unsigned long long)(final.misses-before.misses),
          (unsigned long long)(final.driver_misses-before.driver_misses));
        fflush(stdout);
        nmb_command_buffer_release(cmd);cmd=NULL;
        stage=7;
        if (bad || invalid)goto cleanup;
        rounds++;
    }
    stage=0;
cleanup:
    if (stage)printf("P1blur-error: stage=%u %.180s\n",stage,nmb_last_error());
    if(cmd)nmb_command_buffer_release(cmd);
    if(queue)nmb_queue_release(queue);
    if(sampler)nmb_sampler_release(sampler);
    for(int i=2;i>=0;i--)if(textures[i])nmb_texture_release(textures[i]);
    free(memory);
    printf("P1blur: half=%u width=%u height=%u finished=%u stage=%u\n",(unsigned)half,w,h,rounds,stage);
    fflush(stdout);
    return !stage;
}
