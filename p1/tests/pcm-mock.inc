/* Fake APR transport for the actual PCM state machine. No external devices. */
struct hakios_apr_answer {uint32_t opcode,token,length,words[64];};
typedef bool (*handler_t)(uint8_t,uint16_t,uint32_t,uint32_t,const uint32_t*,uint32_t);
static handler_t handler;
static _Alignas(4096) uint8_t pcm_pages[65536];
static struct {
    unsigned fail,step,post,done,cmd,got,put,invalidates,cleans,reject,timeout,corrupt;
    uint64_t when;
    uint32_t pending[8],base;
} fake;
static void p1_pcm_sync(uintptr_t addr,unsigned len,bool clean){
    assert(addr>=(uintptr_t)pcm_pages && addr+len<=(uintptr_t)pcm_pages+32768 && !(addr&4095));
    if(clean){assert(len==32768);++fake.cleans;}
    else{assert(len==4096);++fake.invalidates;}
}
static bool hakios_audio_dsp_memory(uintptr_t *cpu,uint64_t *bus,uint32_t *len){
    if(fake.fail==1)return false;
    ++fake.got;*cpu=(uintptr_t)pcm_pages;*bus=0x110008000ull;*len=65536;
    if(fake.fail==2)*len=8192;
    if(fake.fail==3)*cpu+=1;
    if(fake.fail==4)*bus+=1;
    return true;
}
static void hakios_audio_dsp_memory_put(void){assert(fake.got && !fake.put);++fake.put;}
static void hakios_adsp_apr_events_second(handler_t fn){handler=fn;}
static bool hakios_adsp_apr(uint8_t svc,uint16_t port,uint32_t token,uint32_t op,const void *data,
    uint32_t len,uint32_t wait,struct hakios_apr_answer *a)
{
    const uint32_t *p=data;
    if(!wait){
        unsigned i=fake.post%8;
        assert(handler && !a && svc==7 && port==0x201 && op==0x10dac && len==20);
        assert(token==0x40000000u+fake.base+fake.post && !fake.pending[i]);
        assert(p[0]==0x10008000u+i*4096 && p[1]==1 && p[2]==37 && p[3]==3840 && p[4]==i);
        if(fake.fail==5 && fake.post==12)return false;
        fake.pending[i]=token;
        if(!fake.post++)fake.when=elapsed+20000;
        return true;
    }
    assert(!token && a && wait==1000);
    static const uint32_t config[]={0x244001,0,0,0,0x1020c,0x10212,24,1,0x100000,0x20000,0x8887,0,48000};
    static const uint32_t encoder[]={0x10da3,28,0,20,0x100002,48000,1,0x201,0};
    static const uint32_t adm[]={0x20000,0xffff4001,0x10312,0x100002,48000,0x201,0};
    static const uint32_t route[]={1,1,0x10002,5};
    static const uint32_t reading[]={0,0,0x10c68,0x10da5,16};
    static const uint32_t map[]={0x10003,0,0x10008000,1,32768};
    #define MATCH(s,v,x) assert(svc==(s) && port==(v) && len==sizeof(x) && !memcmp(p,x,len))
    a->opcode=0x110e8;a->length=8;a->words[0]=op;
    switch(op) {
    case 0x100ef:MATCH(4,0,config);break;
    case 0x100e5:case 0x100e6:assert(svc==4 && !port && len==4 && *p==0x4001);break;
    case 0x10d92:MATCH(7,0,map);a->opcode=0x10d93;a->length=4;a->words[0]=37;break;
    case 0x10db4:MATCH(7,0x201,reading);break;
    case 0x10c10:MATCH(7,0x201,encoder);break;
    case 0x10326:MATCH(8,0x4001,adm);a->opcode=0x10329;a->words[0]=0;a->words[1]=5;break;
    case 0x10325:MATCH(8,0,route);break;
    case 0x10daa:assert(svc==7 && port==0x201 && len==12 && !p[0] && !p[1] && !p[2]);break;
    case 0x10bcd:assert(svc==7 && port==0x201 && !len);break;
    case 0x10327:assert(svc==8 && port==5 && !len);break;
    case 0x10d94:assert(svc==7 && !port && len==4 && *p==37);break;
    default:assert(0);
    }
    ++fake.cmd;
    if(fake.cmd==fake.timeout)return false;
    if(fake.cmd==fake.reject){a->opcode=0x110e8;a->length=8;a->words[0]=op;a->words[1]=9;}
    if(fake.cmd==fake.corrupt)a->length=1;
    return true;
}
static uint32_t mock_reader,mock_frames,mock_until;
static bool hakios_raphael_input_requested(uint32_t n){return n && n==mock_reader && mock_frames<mock_until;}
static void hakios_raphael_input_feed(uint32_t n,const int16_t *p,unsigned frames){
    assert(n && n==mock_reader && frames==960 && p[0]==-32768);mock_frames+=frames;
}
#include "p1-pcm.inc"
static void pcm_tick(void){
    if(!handler || !fake.post || fake.done>=fake.post || elapsed<fake.when || fake.fail==6)return;
    unsigned i=fake.done&7,port=0x201,op=0x10d9a,size=44;
    uint32_t token=fake.pending[i],v[11]={0,0x10008000+i*4096,1,37,3840,0};
    assert(token);
    int16_t *samples=(int16_t *)(pcm_pages+4096*i);
    for(unsigned n=0;n<960;++n){
        samples[2*n]=fake.fail==7?0:(n%2?123:-32768);
        samples[2*n+1]=fake.fail==7?0:(n%3?456:-234);
    }
    if(fake.fail==8){v[3]=3840;v[4]=37;}
    if(fake.done==12){
        switch(fake.fail){
        case 9:token+=8;break;
        case 10:port--;break;
        case 11:op++;break;
        case 12:size=20;break;
        case 13:v[0]=7;break;
        case 14:v[1]+=4096;break;
        case 15:v[2]=0;break;
        case 16:v[3]=0;break;
        case 17:v[4]=3844;break;
        case 18:v[4]=0;break;
        case 19:v[5]=1;break;
        case 20:v[3]=3840;v[4]=37;break;
        }
    }
    assert(handler(7,port,op,token,v,size));
    if(fake.fail==21 && fake.done==12)assert(handler(7,port,op,token,v,size));
    ++fake.done;fake.pending[i]=0;fake.when+=20000;
}
