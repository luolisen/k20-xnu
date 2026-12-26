/* Host synthetic video only. Exercise padded NV12, colour and IDR requests
 * through the exact native encoder used for the iOS bridge. */
#include "../src/camera-avc.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <assert.h>
#include <chrono>
static void nal(const uint8_t *p,size_t n) {
    assert(p && n && n<=1920*1080*3);
    static const uint8_t start[]={0,0,0,1};
    assert(fwrite(start,1,4,stdout)==4 && fwrite(p,1,n,stdout)==n);
}
int main(int argc,char **argv) {
    assert(argc==4);
    int w=atoi(argv[1]),h=atoi(argv[2]),count=atoi(argv[3]),pitch=w+46;
    assert(w>0 && h>0 && count>=8 && count<=120);
    assert(!p1_avc_open(w+1,h,30,7500000,60,1,false));
    assert(!p1_avc_open(1920,1920,30,7500000,60,1,false));
    assert(!p1_avc_open(w,h,0,7500000,60,1,false));
    p1_avc *a=p1_avc_open(w,h,30,7500000,60,3,false);assert(a);
    p1_access_unit u={};
    auto b=(uint8_t *)calloc(pitch,h*3/2);assert(b);
    assert(!p1_avc_encode(a,b,w-1,b,w,0,false,&u));
    assert(!p1_avc_encode(a,b,w,NULL,w,0,false,&u));
    auto begin=std::chrono::steady_clock::now();
    int keyframes=0;
    for(int i=0;i<count;i++){
        for(int r=0;r<h*3/2;r++)assert(fread(b+pitch*r,1,w,stdin)==(size_t)w);
        assert(p1_avc_encode(a,b,pitch,b+pitch*h,pitch,1000LL*i/30,i==5,&u));
        if(!i || i==5)assert(u.sync);
        if(u.sync){keyframes++;nal(u.sps,u.sps_size);nal(u.pps,u.pps_size);}
        for(size_t j=0;j<u.size;){
            assert(u.size-j>=4);
            const uint8_t *s=u.data+j;
            unsigned n=((unsigned)s[0]<<24)|((unsigned)s[1]<<16)|((unsigned)s[2]<<8)|s[3];
            assert(n && n<=u.size-j-4);nal(s+4,n);j+=4+n;
        }
    }
    auto dur=std::chrono::duration<double>(std::chrono::steady_clock::now()-begin).count();
    fprintf(stderr,"encoded=%d keyframes=%d host_elapsed=%.3f\n",count,keyframes,dur);
    p1_avc_close(a);free(b);return 0;
}
