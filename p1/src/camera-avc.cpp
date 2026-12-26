#include "camera-avc.h"
#include <wels/codec_api.h>
#include <stdlib.h>
#include <string.h>
#include <arm_neon.h>

struct p1_avc {
    ISVCEncoder *codec;
    uint8_t *i420,*data;
    int w,h;
    size_t capacity,sps_size,pps_size;
    uint8_t sps[1024],pps[1024];
    bool ready;
    SFrameBSInfo info;
};
void p1_avc_close(struct p1_avc *a) {
    if (!a)return;
    if(a->codec) {
        if(a->ready)a->codec->Uninitialize();
        WelsDestroySVCEncoder(a->codec);
    }
    free(a->i420);free(a->data);free(a);
}
static bool start(struct p1_avc *a,int fps,int bitrate,int interval,int threads,bool full) {
    if(WelsCreateSVCEncoder(&a->codec) || !a->codec)return false;
    int logging=WELS_LOG_ERROR;
    a->codec->SetOption(ENCODER_OPTION_TRACE_LEVEL,&logging);
    SEncParamExt p={};
    if(a->codec->GetDefaultParams(&p))return false;
    p.iUsageType=CAMERA_VIDEO_REAL_TIME;
    p.iComplexityMode=LOW_COMPLEXITY;
    p.iPicWidth=a->w;p.iPicHeight=a->h;
    p.iSpatialLayerNum=p.iTemporalLayerNum=1;
    p.iTargetBitrate=bitrate;p.fMaxFrameRate=(float)fps;
    p.iRCMode=RC_BITRATE_MODE;p.uiIntraPeriod=(unsigned)interval;
    p.iNumRefFrame=1;p.iEntropyCodingModeFlag=0;
    p.iMultipleThreadIdc=(unsigned short)threads;
    p.bEnableDenoise=false;p.bEnableBackgroundDetection=false;
    p.bEnableAdaptiveQuant=false;p.bEnableSceneChangeDetect=false;
    p.bEnableFrameSkip=false;p.bEnableLongTermReference=false;
    p.eSpsPpsIdStrategy=CONSTANT_ID;
    SSpatialLayerConfig &l=p.sSpatialLayers[0];
    l.iVideoWidth=a->w;l.iVideoHeight=a->h;l.fFrameRate=(float)fps;
    l.iSpatialBitrate=bitrate;l.uiProfileIdc=PRO_BASELINE;
    l.sSliceArgument.uiSliceMode=threads>1?SM_FIXEDSLCNUM_SLICE:SM_SINGLE_SLICE;
    l.sSliceArgument.uiSliceNum=(unsigned)threads;
    l.bVideoSignalTypePresent=true;l.uiVideoFormat=5;l.bFullRange=full;
    l.bColorDescriptionPresent=false;
    return a->codec->InitializeExt(&p)==0;
}
struct p1_avc *p1_avc_open(int w,int h,int fps,int bitrate,int interval,int threads,bool full) {
    if(w<128 || h<128 || w>1920 || h>1920 || w*h>1920*1080 || ((w|h)&1) ||
       fps<1 || fps>60 || bitrate<64000 || bitrate>50000000 || interval<1 || interval>600 ||
       threads<1 || threads>4)return NULL;
    p1_avc *a=(p1_avc *)calloc(1,sizeof(p1_avc));
    if(!a)return NULL;
    a->w=w;a->h=h;
    size_t pixels=(size_t)w*h;
    a->capacity=pixels*3+65536;
    a->data=(uint8_t *)malloc(a->capacity);
    a->i420=(uint8_t *)malloc(pixels*3/2);
    if(!a->data || !a->i420 || !start(a,fps,bitrate,interval,threads,full)) {
        p1_avc_close(a);return NULL;
    }
    a->ready=true;
    return a;
}
/* Wels reports Annex B byte counts for individual NALs. Keep parameter
 * sets for CMVideoFormatDescription and emit a 4-byte AVC sample length. */
static bool packet(p1_avc *a,struct p1_access_unit *out) {
    SFrameBSInfo &f=a->info;
    if(f.iLayerNum<1 || f.iLayerNum>MAX_LAYER_NUM_OF_FRAME || f.iFrameSizeInBytes<=0 ||
        (size_t)f.iFrameSizeInBytes>a->capacity)return false;
    size_t left=(size_t)f.iFrameSizeInBytes,total=0;
    bool idr=false,vcl=false;
    for(int i=0;i<f.iLayerNum;i++) {
        const SLayerBSInfo &l=f.sLayerInfo[i];
        if(!l.pBsBuf || !l.pNalLengthInByte || l.iNalCount<=0 || l.iNalCount>MAX_NAL_UNITS_IN_LAYER)return false;
        const uint8_t *p=l.pBsBuf;
        for(int j=0;j<l.iNalCount;j++) {
            int k=l.pNalLengthInByte[j];
            if(k<4 || (size_t)k>left || p[0] || p[1])return false;
            unsigned prefix=p[2]==1?3:(!p[2] && p[3]==1?4:0);
            if(!prefix || (unsigned)k<=prefix)return false;
            const uint8_t *payload=p+prefix;
            size_t n=(size_t)k-prefix;
            if(payload[0]&128)return false;
            unsigned type=payload[0]&31;
            if(type==7 || type==8) {
                if(n>sizeof(a->sps))return false;
                if(type==7){memcpy(a->sps,payload,n);a->sps_size=n;}
                else {memcpy(a->pps,payload,n);a->pps_size=n;}
            } else {
                if(n+4>a->capacity-total)return false;
                uint8_t *dest=a->data+total;
                dest[0]=(uint8_t)(n>>24);dest[1]=(uint8_t)(n>>16);dest[2]=(uint8_t)(n>>8);dest[3]=(uint8_t)n;
                memcpy(dest+4,payload,n);total+=n+4;
                idr|=type==5;vcl|=type==5 || type==1;
            }
            left-=(size_t)k;p+=k;
        }
    }
    if(left || !vcl || !a->sps_size || !a->pps_size || !total)return false;
    *out={a->data,a->sps,a->pps,total,a->sps_size,a->pps_size,idr};
    return true;
}
bool p1_avc_encode(struct p1_avc *a,const uint8_t *y,size_t sy,const uint8_t *uv,size_t suv,
                   int64_t ms,bool force,struct p1_access_unit *out) {
    if(!out)return false;
    *out={};
    if(!a || !a->ready || !y || !uv || sy<(size_t)a->w || suv<(size_t)a->w ||
       sy>65536 || suv>65536 || ms<0)return false;
    unsigned w=(unsigned)a->w,h=(unsigned)a->h;
    uint8_t *u=a->i420+w*h,*v=u+w*h/4;
    for(unsigned r=0;r<h;r++)memcpy(a->i420+r*w,y+r*sy,w);
    for(unsigned r=0;r<h/2;r++) {
        const uint8_t *line=uv+r*suv;
        unsigned j=0,k=r*(w/2);
        for(;j+32<=w;j+=32) {
            uint8x16x2_t q=vld2q_u8(line+j);
            vst1q_u8(u+k+j/2,q.val[0]);vst1q_u8(v+k+j/2,q.val[1]);
        }
        for(;j<w;j+=2){u[k+j/2]=line[j];v[k+j/2]=line[j+1];}
    }
    SSourcePicture pic={};
    pic.iColorFormat=videoFormatI420;pic.iPicWidth=a->w;pic.iPicHeight=a->h;
    pic.iStride[0]=a->w;pic.iStride[1]=pic.iStride[2]=a->w/2;
    pic.pData[0]=a->i420;pic.pData[1]=u;pic.pData[2]=v;pic.uiTimeStamp=ms;
    memset(&a->info,0,sizeof(a->info));
    if(force && a->codec->ForceIntraFrame(true))return false;
    return !a->codec->EncodeFrame(&pic,&a->info) && packet(a,out);
}
