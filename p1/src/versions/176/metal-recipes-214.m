// SPDX-License-Identifier: MIT
// Use the V24 QuartzCore cache recipes with the functions actually present
// in 20F66. No Metal.framework call, window, display takeover, or draw here.
#import <Metal/Metal.h>
#include "bridge/NativeMetalObjects.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#include "blur.inc"
static unsigned blur_attempts,blur_correct;
enum { QC_FUNCTIONS = 141, QC_BYTES = 1014208, QC_NAME = 256 };
static void attachment(struct NmbColorAttachment *a, MTLPixelFormat fmt) {
    a->format=fmt;
    a->source_rgb=a->source_alpha=MTLBlendFactorOne;
    a->write_mask=MTLColorWriteMaskAll;
}
static bool render_pair(NmbDevice *dev,NmbLibrary *lib,const char *vs,const char *fs,bool blur) {
    struct NmbRenderPipelineDescriptor d={0};
    d.vertex=nmb_function_new(lib,vs);
    d.fragment=nmb_function_new(lib,fs);
    d.samples=d.rasterization=d.vertex_inputs=1;
    attachment(&d.colors[0],blur?MTLPixelFormatRGBA16Float:MTLPixelFormatBGRA8Unorm);
    const bool path=!strncmp(vs,"path_blit_",10);
    if (path) {
        attachment(&d.colors[1],MTLPixelFormatBGRA8Unorm);
        attachment(&d.colors[2],MTLPixelFormatR32Float);
    }
    d.layouts[0]=(struct NmbVertexLayout){blur?40:64,MTLVertexStepFunctionPerVertex,1};
    if (blur) {
        d.attributes[0]=(struct NmbVertexAttribute){MTLVertexFormatFloat4,0,0};
        d.attributes[1]=(struct NmbVertexAttribute){MTLVertexFormatFloat2,16,0};
        d.attributes[3]=(struct NmbVertexAttribute){MTLVertexFormatFloat4,24,0};
    } else {
        const MTLVertexFormat fmt[]={MTLVertexFormatFloat4,MTLVertexFormatFloat2,
            MTLVertexFormatFloat2,MTLVertexFormatFloat4,MTLVertexFormatFloat};
        const unsigned offset[]={0,16,24,32,48};
        for (unsigned i=0;i<5;i++) d.attributes[i]=(struct NmbVertexAttribute){fmt[i],offset[i],0};
    }
    bool valid=d.vertex && d.fragment && nmb_function_type(d.vertex)==MTLFunctionTypeVertex &&
               nmb_function_type(d.fragment)==MTLFunctionTypeFragment;
    NmbRenderPipeline *s=valid?nmb_render_pipeline_new(dev,&d):NULL;
    printf("P1qc: kind=%s vertex=%s fragment=%s valid=%d stride=%llu colors=%d ok=%d\n",
        blur?"blur":"render",vs,fs,valid,(unsigned long long)d.layouts[0].stride,path?3:1,!!s);
    if (!s) printf("P1qc-error: %.320s\n",nmb_last_error());
    if (s && blur) {
        bool half=strstr(fs,"_lph")!=NULL;
        blur_attempts++;
        if (p1_blur(dev,s,half,32,24)) {
            blur_correct++;blur_attempts++;
            if (p1_blur(dev,s,half,123,65))blur_correct++;
        }
    }
    if (s) nmb_render_pipeline_release(s);
    if (d.vertex) nmb_function_release(d.vertex);
    if (d.fragment) nmb_function_release(d.fragment);
    return !!s;
}
static bool kernel(NmbDevice *dev,NmbFunction *fn,const char *name,bool tile) {
    bool ok;
    if (tile) {
        // All four 20F66 entries read an implicit imageblock with exactly
        // color(0) of type half4. Single-sample half4 input, not MSAA by name.
        NmbTilePipelineDescriptor d={0};
        d.tile=fn;d.formats[0]=MTLPixelFormatRGBA16Float;d.samples=1;
        NmbRenderPipeline *s=nmb_tile_pipeline_new(dev,&d,NULL);
        ok=!!s;
        if (s) nmb_render_pipeline_release(s);
    } else {
        NmbComputePipeline *s=nmb_compute_pipeline_new(dev,fn);
        ok=!!s;
        if (s) nmb_compute_pipeline_release(s);
    }
    printf("P1qc: kind=%s name=%s ok=%d\n",tile?"tile":"compute",name,ok);
    if (!ok) printf("P1qc-error: %.320s\n",nmb_last_error());
    return ok;
}
static int census(NmbDevice *dev,NmbLibrary *lib) {
    char names[QC_FUNCTIONS][QC_NAME]={{0}};
    unsigned types[QC_FUNCTIONS]={0},ok[4]={0},count[4]={0};
    if (nmb_library_function_count(lib)!=QC_FUNCTIONS) return 10;
    for (unsigned i=0;i<QC_FUNCTIONS;i++) {
        size_t n=nmb_library_function_name(lib,i,names[i],QC_NAME);
        if (!n || n>=QC_NAME || !names[i][0]) return 11;
        for (unsigned j=0;j<i;j++) if (!strcmp(names[i],names[j])) return 12;
        NmbFunction *fn=nmb_function_new(lib,names[i]);
        if (!fn) return 13;
        types[i]=(unsigned)nmb_function_type(fn);
        if (types[i]==MTLFunctionTypeKernel) {
            bool tile=!strncmp(names[i],"tile_downsample_",16);
            count[tile]++;
            ok[tile]+=kernel(dev,fn,names[i],tile);
        }
        nmb_function_release(fn);
    }
    for (unsigned i=0;i<QC_FUNCTIONS;i++) if (types[i]==MTLFunctionTypeVertex) {
        char other[QC_NAME];memcpy(other,names[i],sizeof(other));
        char *mark=strstr(other,"_vert_");
        if (!mark) mark=strstr(other,"_vert");
        if (!mark) continue;
        memcpy(mark,"_frag",5);
        for (unsigned j=0;j<QC_FUNCTIONS;j++) if (types[j]==MTLFunctionTypeFragment && !strcmp(other,names[j])) {
            count[2]++;ok[2]+=render_pair(dev,lib,names[i],other,false);break;
        }
    }
    for (unsigned i=0;i<2;i++) {
        count[3]++;
        ok[3]+=render_pair(dev,lib,i?"downsample_blur_vert_lph":"downsample_blur_vert_lpf",
            i?"narrow_blur_7_frag_lph":"narrow_blur_7_frag_lpf",true);
    }
    printf("P1qc: functions=%d compute=%u/%u tile=%u/%u render=%u/%u blur=%u/%u\n",QC_FUNCTIONS,
           ok[0],count[0],ok[1],count[1],ok[2],count[2],ok[3],count[3]);
    if (count[0]!=3 || count[1]!=4 || count[2]!=21 || count[3]!=2) return 14;
    return memcmp(ok,count,sizeof(ok))?3:0;
}
int p1_qc_recipes(const char *loader,const char *cache,const char *file) {
    FILE *f=fopen(file,"rb");
    if (!f) return 5;
    void *bytes=malloc(QC_BYTES);
    bool full=bytes && fread(bytes,1,QC_BYTES,f)==QC_BYTES && fgetc(f)==EOF && !ferror(f);
    fclose(f);
    NmbDevice *d=full?nmb_device_open(loader,cache):NULL;
    NmbLibrary *lib=d?nmb_library_new(d,bytes,QC_BYTES,false):NULL;
    blur_attempts=blur_correct=0;
    int code=lib?census(d,lib):6;
    if (!lib) printf("P1qc-error: %.320s\n",nmb_last_error());
    if (lib) nmb_library_release(lib);
    if (d) nmb_device_release(d);
    free(bytes);
    printf("P1qc: closed=1 result=%d\n",code);
    fflush(stdout);
    printf("P1blur: attempted=%u correct=%u\n",blur_attempts,blur_correct);
    fflush(stdout);
    return code?code:(blur_correct==4?0:4);
}
