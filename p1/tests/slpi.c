/* Exercise the XNU parsers with the untouched sensor image and a host-only SMEM directory. */
#include <stdint.h>
#include <stdbool.h>
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include "smem-types.inc"
#define P1_SLPI_HOST_TEST 1
#define SMEM_SIZE 0x200000u
#define SMEM_CANARY 0xa5a5
#define SMEM_US 0
#define HAKIOS_SOC_BASE 1
#define START 0x10000u
static uint8_t mem[0x1000];
static int mutate,reads;
static uint32_t mode=1;
static bool audio,store;
bool hakios_raphael_store_av(void){return store;}
static uint32_t attenuation=240;
static const char *missing,*extra;
static bool hakios_is_raphael(void){return true;}
static int pe_arm_get_soc_base_phys(void){return HAKIOS_SOC_BASE;}
static bool PE_parse_boot_argn(const char *key,uint32_t *val,size_t bytes) {
    assert(bytes==4);
    if(missing && !strcmp(key,missing))return false;
    if (store && !strcmp(key,"btr")) {*val=9;return true;}
    if (audio) {
        if (!strcmp(key,"adsp")) {*val=1;return true;}
        if (!strcmp(key,"sound")) {*val=4;return true;}
        if (!strcmp(key,"sound_below")) {*val=attenuation;return true;}
        if (!strcmp(key,"sound_gain")) {*val=0;return true;}
    }
    const struct {const char *k; unsigned v;} a[]={
        {"p1_slpi",mode},{"ufs",2},{"ufs_write",0},{"modem",0},{"adsp",0},{"p1_rmtfs",1},
        {"wifi",1},{"wifi_file",0},{"ipa_preboot",2},{"cpus",7},{"cpufreq",3},{"power_policy",1},{"chg",0}
    };
    for(unsigned i=0;i<sizeof(a)/sizeof(*a);++i)if(!strcmp(a[i].k,key)){*val=a[i].v;return true;}
    *val=0;
    return extra && !strcmp(key,extra);
}
static unsigned line=64;
static uint32_t smem_partition(uint16_t a,uint16_t b,uint32_t *l,uint32_t *size){
    assert(a==0 && b==3);*l=line;*size=sizeof(mem);return START;
}
static bool smem_peek(uint64_t pos,void *dst,uint32_t n){
    assert(pos>=START && pos+n<=START+sizeof(mem));
    if(pos==START && ++reads==2 && mutate)mem[12]^=1;
    memcpy(dst,mem+(pos-START),n);return true;
}
#include "p1-slpi-survey.inc"
#include "p1-slpi-memory.h"
#include "p1-dsp-pair.h"

static void load_segments(const struct p1_slpi_image *m,const uint8_t *p) {
    const unsigned len=P1_SLPI_LENGTH,n=P1_SLPI_BYTES,guard=64;
    uint8_t *buf=malloc(len+2*guard),*mirror=malloc(len+2*guard);
    assert(buf && mirror);
    uint8_t *dst=buf+guard;
    memset(buf,0x5a,len+2*guard);memset(mirror,0x5a,len+2*guard);
    assert(p1_slpi_memory(dst,len,p,n,m,false));
    unsigned gaps=0,tails=0,bss=0;
    for(unsigned i=0;i<P1_SLPI_COUNT;i++) {
        struct p1_slpi_segment a=m->seg[i];
        uint8_t *expect=mirror+guard+a.offset;
        memcpy(expect,p+a.pos,a.bytes);memset(expect+a.bytes,0,a.memory-a.bytes);
        if(i) gaps+=a.offset-(m->seg[i-1].offset+m->seg[i-1].memory);
        tails+=a.memory%8!=0;
        bss+=a.memory-a.bytes;
    }
    assert(gaps && tails && bss==m->zero_bytes && m->payload+gaps+bss==len);
    assert(!memcmp(buf,mirror,len+2*guard) && p1_slpi_memory(dst,len,p,n,m,true));
    for(unsigned i=0;i<P1_SLPI_COUNT;i++) {
        struct p1_slpi_segment a=m->seg[i];
        unsigned at=a.offset+a.memory-1;
        dst[at]^=1;
        assert(!p1_slpi_memory(dst,len,p,n,m,true));
        dst[at]^=1;
    }
    assert(!p1_slpi_memory(dst+1,len,p,n,m,false) && !p1_slpi_memory(dst,len-1,p,n,m,false));
    assert(!p1_slpi_memory(dst,len,p,n-1,m,false) && !p1_slpi_memory(dst,len,p,n,NULL,false));
    assert(!p1_slpi_memory(NULL,len,p,n,m,false) && !p1_slpi_memory(dst,len,NULL,n,m,false));
    for(unsigned i=0;i<14;i++) {
        struct p1_slpi_image bad=*m;
        struct p1_slpi_segment *seg=bad.seg;
        switch(i) {
            case 0:bad.pages++;break;case 1:bad.payload--;break;case 2:bad.zero_bytes++;break;
            case 3:seg[0].offset=8;break;case 4:seg[1].offset=0;break;case 5:seg[1].offset++;break;
            case 6:seg[2].memory=0;break;case 7:seg[2].memory=UINT32_MAX;break;
            case 8:seg[4].pos++;break;case 9:seg[4].bytes=UINT32_MAX;break;
            case 10:seg[7].memory=seg[7].bytes-1;break;case 11:seg[P1_SLPI_COUNT-1].memory--;break;
            case 12:seg[P1_SLPI_COUNT-1].bytes=1;break;case 13:seg[3].offset=len;break;
        }
        assert(!p1_slpi_memory(dst,len,p,n,&bad,false));
    }
    assert(!memcmp(buf,mirror,len+2*guard));
    free(mirror);free(buf);
}
static void directory(void) {
    struct smem_partition h={{'$','P','R','T'},0,3,sizeof(mem),sizeof(h),sizeof(mem),{0}};
    struct p1_slpi_view v={0};
    memcpy(mem,&h,sizeof(h));assert(p1_slpi_directory(&v) && !v.entries && v.space==sizeof(mem)-sizeof(h));
    struct smem_entry a={SMEM_CANARY,481,32,2,8,0},b={SMEM_CANARY,478,64,4,0,0};
    h.free_uncached+=sizeof(a)+8+32;h.free_cached-=64+64;
    memcpy(mem,&h,sizeof(h));memcpy(mem+sizeof(h),&a,sizeof(a));memcpy(mem+sizeof(mem)-64,&b,sizeof(b));
    assert(p1_slpi_directory(&v) && v.found[0]==30 && v.found[2]==60 && v.entries==2);
    uint8_t saved[sizeof(mem)];memcpy(saved,mem,sizeof(mem));
    for(unsigned i=0;i<13;i++){
        memcpy(mem,saved,sizeof(mem));line=64;reads=mutate=0;
        struct smem_partition k=h;struct smem_entry u=a,c=b;
        switch(i){
            case 0:k.free_uncached--;break;case 1:k.free_cached++;break;
            case 2:k.size++;break;case 3:k.host1=2;break;case 4:u.canary=0;break;
            case 5:u.size=UINT32_MAX;break;case 6:c.size=UINT32_MAX;break;
            case 7:c.item=u.item;break;case 8:u.padding_data=u.size;break;
            case 9:line=3;break;case 10:mutate=1;break;case 11:k.free_cached=0;break;
            case 12:k.free_uncached=0;break;
        }
        memcpy(mem,&k,sizeof(k));memcpy(mem+sizeof(k),&u,sizeof(u));memcpy(mem+sizeof(mem)-64,&c,sizeof(c));
        assert(!p1_slpi_directory(&v) && !v.entries && !v.bytes);
    }
}
int main(int argc,char **argv) {
    assert(argc==2 && p1_slpi_allowed());
    mode=9;audio=true;assert(p1_slpi_allowed());
    mode=10;assert(p1_slpi_allowed());
    mode=11;assert(!p1_slpi_allowed());store=true;assert(p1_slpi_allowed());
    missing="btr";assert(!p1_slpi_allowed());missing=NULL;
    extra="p1_rf";assert(!p1_slpi_allowed());extra=NULL;
    mode=12;assert(p1_slpi_allowed());
    const char *diagnostics[]={"haptic","torch","p1_gnss","p1_meas","p1_xtra"};
    for(unsigned i=0;i<sizeof(diagnostics)/sizeof(*diagnostics);i++){
        extra=diagnostics[i];assert(!p1_slpi_allowed());extra=NULL;
    }
    missing="btr";assert(!p1_slpi_allowed());missing=NULL;
    store=false;assert(!p1_slpi_allowed());store=true;
    mode=13;assert(!p1_slpi_allowed());mode=10;assert(!p1_slpi_allowed());
    store=false;mode=9;
    missing="sound_gain";assert(!p1_slpi_allowed());missing=NULL;
    attenuation=239;assert(!p1_slpi_allowed());attenuation=240;
    extra="mic";assert(!p1_slpi_allowed());extra=NULL;
    mode=8;assert(!p1_slpi_allowed());audio=false;
    assert(p1_dsp_disjoint(1,2,3,4,7) && p1_dsp_disjoint(3,4,1,2,7));
    assert(!p1_dsp_disjoint(1,3,3,4,7) && !p1_dsp_disjoint(1,0,3,4,7));
    assert(!p1_dsp_disjoint(1,1,0xfffffff0u,32,0xffffffffu));
    assert(p1_dsp_audio_route(5,3,0x80001b21u,3));
    assert(!p1_dsp_audio_route(5,3,0x80001b21u,0x10003));
    assert(!p1_dsp_audio_route(5,3,0x800005a1u,3));
    assert(!p1_dsp_audio_route(5,3,0x80001b21u,4));
    for(unsigned i=0;i<257;++i) for(unsigned j=0;j<257;++j)
        assert(p1_dsp_distinct(5,3,i,j)==(i!=5 && j!=3 && i<256 && j<256));
    mode=0;assert(!p1_slpi_allowed());mode=9;assert(!p1_slpi_allowed());mode=8;assert(p1_slpi_allowed());mode=7;assert(p1_slpi_allowed());mode=6;assert(p1_slpi_allowed());mode=5;assert(p1_slpi_allowed());mode=4;assert(p1_slpi_allowed());mode=3;assert(p1_slpi_allowed());mode=2;assert(p1_slpi_allowed());
    missing="modem";assert(!p1_slpi_allowed());missing=NULL;
    extra="p1_join";assert(!p1_slpi_allowed());extra="cam";assert(!p1_slpi_allowed());extra=NULL;
    FILE *f=fopen(argv[1],"rb");assert(f);
    uint8_t *p=malloc(P1_SLPI_BYTES);assert(p && fread(p,1,P1_SLPI_BYTES,f)==P1_SLPI_BYTES && fgetc(f)==EOF);fclose(f);
    struct p1_slpi_image m;
    assert(p1_slpi_plan(p,P1_SLPI_BYTES,&m) && m.payload==P1_SLPI_BYTES-P1_SLPI_MDT);
    unsigned total=m.payload,zeros=m.zero_bytes;
    assert(m.pages*4096==P1_SLPI_LENGTH);
    load_segments(&m,p);
    for(unsigned i=0;i<P1_SLPI_COUNT;++i) {
        struct p1_slpi_segment s=m.seg[i];
        assert(s.pos+s.bytes<=P1_SLPI_BYTES && s.offset+s.memory<=P1_SLPI_LENGTH);
        if(i)assert(m.seg[i-1].offset+m.seg[i-1].memory<=s.offset);
    }
    for(unsigned i=0;i<256;++i)assert(!p1_slpi_plan(p,i,&m) && !m.payload);
    unsigned pos[]={0,16,24,28,44,52+16,52+32+24,52+64+12,52+64+20,52+64+24+3,P1_SLPI_MDT-1,P1_SLPI_MDT,P1_SLPI_BYTES-1};
    for(unsigned i=0;i<sizeof(pos)/sizeof(*pos);i++){
        p[pos[i]]^=1;assert(!p1_slpi_plan(p,P1_SLPI_BYTES,&m) && !m.payload);p[pos[i]]^=1;
    }
    assert(!p1_slpi_plan(NULL,P1_SLPI_BYTES,&m) && !p1_slpi_plan(p,P1_SLPI_BYTES,NULL));
    free(p);directory();printf("SLPI payload=%u zero=%u dirs=13 short=256 damaged=13\n",total,zeros);return 0;
}
