/* Actual P1 kernel client and QMI encoder, deterministic QRTR fault cases. */
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <assert.h>
#include <errno.h>
#include <stdarg.h>
#define LCK_MTX_DECLARE(n,g) int n
static int dsp_lock;
static void lck_mtx_lock(int *m) { assert(!*m); *m=1; }
static void lck_mtx_unlock(int *m) { assert(*m); *m=0; }
static uint64_t elapsed;
static uint64_t now_us(void) { return elapsed; }
static void ngd_pause(void);
#ifdef P1_PCM_TEST
static void pcm_tick(void);
static void sleep_ms(unsigned ms) { elapsed+=1000*ms;ngd_pause();pcm_tick(); }
#else
static void sleep_ms(unsigned ms) { elapsed+=1000*ms;ngd_pause(); }
#endif
static void sleep_us(unsigned us) { elapsed+=us;ngd_pause(); }
static bool dsp_started,raphael;
static bool hakios_is_raphael(void){return raphael;}
static char trace[8192];
static void tell(const char *fmt,...) {
    va_list args;va_start(args,fmt);size_t n=strlen(trace);
    int x=vsnprintf(trace+n,sizeof(trace)-n,fmt,args);va_end(args);assert(x>0 && (size_t)x<sizeof(trace)-n);
}
#define QRTR_CONTROL 0xfffffffeu
#define QRTR_US 1u
enum { QRTR_DATA=1,QRTR_HELLO=2,QRTR_BYE=3,QRTR_NEW_SERVER=4,QRTR_DEL_SERVER=5,QRTR_DEL_CLIENT=6 };
struct qrtr_header { uint32_t version,type,from_node,from_port,confirm,size,to_node,to_port; };
struct qrtr_control { uint32_t command,words[4]; };
static int qrtr_out_packet(uint32_t,uint32_t,uint32_t,uint32_t,const void *,uint32_t);
typedef uintptr_t vm_offset_t;
#define VM_WIMG_IO 17
static bool wake_case;
static uint32_t wake_read(vm_offset_t);
static void wake_write(vm_offset_t,uint32_t);
static int fault,sends,closes,maps,unmaps,reads,pinmaps,pinunmaps;
static vm_offset_t ml_io_map_unmappable(vm_offset_t pa,unsigned size,unsigned mode){
    if(pa==0x3d8c000){
        assert(size==0x4000 && mode==VM_WIMG_IO && maps==1 && sends==2 && !unmaps);
        ++pinmaps;return 0x20000;
    }
    assert(pa==0x171c0000 && size==0x4000 && mode==VM_WIMG_IO && sends==2);
    maps++;return fault==46?0:0x10000;
}
static void ml_io_unmap(vm_offset_t base,unsigned size){
    if(base==0x20000){assert(pinmaps==1 && !pinunmaps && size==0x4000);pinunmaps++;return;}
    assert(base==0x10000 && size==0x4000 && maps==1 && sends==2);unmaps++;
}
static uint32_t ngd_read(vm_offset_t);
static void wr(vm_offset_t,uint32_t);
static void settle(void);
static uint32_t rd(vm_offset_t a) {
    assert(maps==1 && !unmaps && sends==2);
    reads++;
    if(a>=0x20000){
        assert((a==0x23000||a==0x23004||a==0x23008) && pinmaps==1 && !pinunmaps);
        if(wake_case)return wake_read(a);
        return a==0x23000?0x2c1:a==0x23004?3:0;
    }
    if(fault>=60)return ngd_read(a);
    if(a==0x10000)return fault==47?0xffffffff:fault==48?0:0x20000;
    assert(a==(fault==48?0x10800:0x11000)+(reads==2?4:0));
    return fault==49?0xffffffff:reads==2?2:1;
}
#ifdef P1_PCM_TEST
#include "pcm-mock.inc"
#else
static bool p1_pcm_wanted(void) {assert(0);return false;}
static bool p1_pcm_afe_start(void){assert(0);return false;}
static bool p1_pcm_capture(uint64_t due,bool (*fn)(void *),void *arg){
    (void)due;(void)fn;(void)arg;assert(0);return false;
}
static bool p1_pcm_end(void){assert(0);return false;}
#endif
#include "p1-slim.inc"
static void event(unsigned cmd,unsigned node,unsigned service,unsigned instance,unsigned port){
    struct qrtr_header h={.from_node=node,.type=cmd,.size=20};
    struct qrtr_control c={cmd,{service,instance,node,port}};
    p1_slim_event(&h,&c);
}
static int qrtr_out_packet(uint32_t type,uint32_t from,uint32_t peer,uint32_t port,const void *data,uint32_t len){
    assert(!p1_slim_lock && dsp_lock && from==0x4000 && peer==77);
    if(type==QRTR_DEL_CLIENT) {
        const struct qrtr_control *c=data;
        assert(port==QRTR_CONTROL && len==20 && c->command==type && c->words[0]==1 && c->words[1]==from);
        closes++;return 0;
    }
    if (sends) {
        assert(sends<=2 && type==QRTR_DATA && port==358 && len==14 && !((sends==2)&&maps&&!unmaps&&fault!=46));
        const uint8_t gold_pm[]={0,(uint8_t)(sends+1),0,33,0,7,0,1,4,0,(uint8_t)(sends==1?2:1),0,0,0};
        assert(!memcmp(data,gold_pm,len));sends++;
        if(sends==2 && fault==42)return EIO;
        if((sends==2 && fault==43)||(sends==3 && fault==50))return 0;
        if(sends==2 && fault==44){event(QRTR_BYE,77,0,0,0);return 0;}
        uint8_t b[]={2,(uint8_t)sends,0,33,0,7,0,2,4,0,0,0,0,0};
        if(sends==2 && fault==41)b[10]=1;
        if(sends==3 && fault==45)b[12]=90;
        if(sends==2 && fault==51)b[1]--;
        struct qrtr_header h={1,1,77,358,0,14,1,from};
        p1_slim_receive(&h,b);
        return 0;
    }
    static const uint8_t gold[]={0,1,0,32,0,14,0,1,4,0,0,0,0,0,16,4,0,2,0,0,0};
    assert(type==QRTR_DATA && port==358 && len==sizeof(gold) && !memcmp(data,gold,len));sends++;
    if(fault==1)return EIO;
    if(fault==2)return 0;
    uint8_t reply[15]={2,1,0,32,0,7,0,2,4,0,0,0,0,0,0};
    struct qrtr_header h={1,1,77,358,0,14,1,from};
    if(fault==3)event(QRTR_BYE,77,0,0,0);
    if(fault==4)event(QRTR_DEL_SERVER,77,769,1,358);
    if(fault==5)h.from_node++;
    if(fault==6)h.from_port++;
    if(fault==7)h.to_node++;
    if(fault==8)h.to_port++;
    if(fault>=9 && fault<=22)reply[fault-9]++;
    if(fault>=23 && fault<=38)h.size=fault-23;
    if(fault==39)h.type=QRTR_HELLO;
    if(fault==40)event(QRTR_NEW_SERVER,77,769,1,451);
    p1_slim_receive(&h,reply);
    if(!fault){reply[10]=1;p1_slim_receive(&h,reply);}
    return 0;
}
static void reset(void) {
    memset(&p1_slim,0,sizeof(p1_slim));memset(trace,0,sizeof(trace));
    p1_slim_mode=1;raphael=dsp_started=true;elapsed=0;pinmaps=pinunmaps=maps=unmaps=reads=sends=closes=0;
    event(QRTR_HELLO,77,0,0,0);
}
#include "ngd-mock.inc"
#include "tavil-mock.inc"
#include "wake-mock.inc"
#ifdef P1_WCD_TEST
#include "wcd-mock.inc"
#else
bool hakios_raphael_tavil_clock(bool acquire,unsigned *dirty){
    (void)acquire;(void)dirty;assert(0);return false;
}
#endif
int main(void) {
    for(fault=0;fault<=40;fault++){
        reset();event(QRTR_NEW_SERVER,77,769,1,358);p1_slim_probe();
        assert(!dsp_lock && !p1_slim_lock && !p1_slim.waiting && sends==1 && closes==1);
        assert(!!strstr(trace,"selected=1 close=0")==(!fault || fault==37));
        assert(elapsed<=1000000);p1_slim_probe();assert(sends==1 && closes==1);
    }
    for(unsigned i=0;i<12;i++){
        reset();
        if(i==0)p1_slim_mode=0;
        if(i==1)raphael=false;
        if(i==2)dsp_started=false;
        if(i==3)event(QRTR_BYE,77,0,0,0);
        if(i==4)event(QRTR_HELLO,88,0,0,0);
        event(QRTR_NEW_SERVER,i==5?78:77,i==6?768:769,i==7?257:1,i==8?0:i==9?QRTR_CONTROL:358);
        if(i==10)event(QRTR_NEW_SERVER,77,769,1,359);
        if(i==11)event(QRTR_DEL_SERVER,77,769,1,358);
        p1_slim_probe();assert(!sends && !closes && !dsp_lock && !p1_slim_lock);
    }
    for(unsigned mode=2;mode<=3;mode++){
        for(fault=0;fault<=51;fault++){
            reset();p1_slim_mode=mode;
            event(QRTR_NEW_SERVER,77,769,1,358);p1_slim_probe();
            bool ok=fault==0||fault==37||fault>40;
            bool active=ok && !(fault>=41 && fault<=44) && fault!=51;
            bool released=ok && fault!=44 && fault!=45 && fault!=50;
            bool access=mode==3 && active;
            assert(!dsp_lock && !p1_slim_lock && !p1_slim.waiting && elapsed<=1000000);
            assert(sends==(!ok?1:fault==44?2:3) && closes==1);
            assert(!!strstr(trace,"active=1")==active);
            assert(!!strstr(trace,"released=1")==released);
            assert(!!strstr(trace,"inspected=1")==(access && fault!=46 && fault!=47 && fault!=49));
            assert(maps==access && unmaps==(access && fault!=46));
            assert(reads==(!access||fault==46?0:fault==47?1:3));
        }
    }
    ngd_cases();
    tavil_cases();
    wake_cases();
    puts("SLIMbus select: 41 transaction, 12 gate and 104 power/status cases");
    return 0;
}
