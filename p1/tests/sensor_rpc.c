/* Exercise the production packet builder and MMU journal against RAM. */
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include "p1-srpc-wire.h"
typedef uintptr_t vm_offset_t;
static uint32_t bus[P1_SRPC_SPAN/4],old[P1_SRPC_SPAN/4];
static _Alignas(16384) uint8_t t[16384],data[P1_SRPC_BYTES],expected[P1_SRPC_BYTES];
static unsigned writes,badwrite,delay,refuse,interfere,stuck,syncs;
static int wrong,quirk,deny_cbar;
static uint64_t kvtophys(vm_offset_t va) {
    bool table=va>=(uintptr_t)t && va<(uintptr_t)t+sizeof(t);
    uint64_t off=va-(table?(uintptr_t)t:(uintptr_t)data);
    assert(off<(table?sizeof(t):sizeof(data)));
    if (wrong && !table && off<4096) {
        if (wrong==1) return 0;
        if (wrong==2) return off+1;
        if (wrong==3) return (1ull<<36)+off;
        if (wrong==4) return 0x100000000ull+off;
        if (wrong==5 && off) return 0x200002000ull;
    }
    return (table?0x100000000ull:0x200000000ull)+off+4096*(off/4096);
}
static void p1_sd_sync(vm_offset_t base,unsigned n) {
    assert((base==(uintptr_t)t && n==sizeof(t)) || (base==(uintptr_t)data && n==sizeof(data)));
    syncs++;
}
static void sleep_ms(unsigned ms) {assert(ms==1);delay++;}
static void settle(void) {}
static uint32_t rd(vm_offset_t x) {
    assert(x<sizeof(bus) && !(x%4));
    if (stuck && x==0x817f4 && writes) return 1;
    if (interfere && x==0x81030 && writes==4) return bus[x/4]^1;
    return bus[x/4];
}
static void wr(vm_offset_t x,uint32_t value) {
    assert(x<sizeof(bus) && !(x%4));writes++;
    if ((x&4095)==0x610 || (x&4095)==0x7f0) {assert((x&4095)==0x610 || value==~0u);return;}
    if (quirk && x==0xc04 && value==0x200ff) return;
    if (quirk && x==0xc04 && value==0x100ff) {
        assert(!(bus[0x804/4]>>31));
        if (quirk==1) value=0x200ff;
    }
    if (deny_cbar && x==0x1004 && !value) return;
    if (x==0x81058) {bus[x/4]&=~value;return;}
    if (refuse==writes) return;
    if (writes==badwrite) value^=x==0x1004?0x10000u:1u;
    bus[x/4]=value;
}
#include "p1-srpc-dma.inc"
static void reset(void) {
    memset(&p1_sd,0,sizeof(p1_sd));
    memset(bus,0,sizeof(bus));memset(data,0,sizeof(data));
    bus[0]=0x270406;bus[0x20/4]=0x4c017e5e;bus[0x24/4]=0x60000038;bus[0x28/4]=0x1000;
    bus[0x800/4]=0x80000640;bus[0xc00/4]=0;
    bus[0x804/4]=0;bus[0xc04/4]=0x200ff;
    bus[0x81000/4]=0x3ff7e71e;
    bus[0x81020/4]=0xabcdf000;bus[0x81030/4]=0x12345;
    memcpy(old,bus,sizeof(bus));
    p1_sd.tables=(uintptr_t)t;p1_sd.data=(uintptr_t)data;
    writes=badwrite=delay=refuse=interfere=stuck=syncs=0;wrong=quirk=deny_cbar=0;
}
static void mapping(void) {
    reset();
    assert(p1_sd_tables() && syncs==2);
    const uint64_t *a=(const uint64_t *)t,*b=a+512,*c=b+512;
    for(unsigned i=0;i<512;i++) {
        assert(a[i]==(i==6?0x100002003ull:0));
        assert(b[i]==(i==0?0x100004003ull:0));
        assert(c[i]==(i<16?((0x200000000ull+8192*i)|P1_SD_PTE):0));
        assert(c[512+i]==0);
    }
    for(wrong=1;wrong<=5;wrong++) assert(!p1_sd_tables());
    wrong=0;
    assert(p1_sd_publish() && p1_sd_owned() && p1_sd.where==18);
    assert(p1_sd.index==1 && p1_sd.context==1 && bus[0x804/4]==0x800005a1 && bus[0xc04/4]==1);
    assert(bus[0x81020/4]==0 && bus[0x81024/4]==0x10001 && bus[0x81000/4]==P1_SD_SCTLR);
    assert(p1_sd_restore() && !memcmp(bus,old,sizeof(bus)));
    assert(p1_sd_restore());
    for (unsigned n=1;n<=17;n++) {
        reset();badwrite=n;
        bool ok=p1_sd_publish();
        if (n==12 || n==13 || n==14) assert(ok); /* write-only TLB commands are tested by busy status below */
        else {if (ok) fprintf(stderr,"undetected write %u\n",n);assert(!ok);}
        badwrite=0;
        assert(p1_sd_restore() && !memcmp(bus,old,sizeof(bus)));
    }
    reset();stuck=1;
    assert(!p1_sd_publish() && delay==100 && p1_sd.changed==11);
    stuck=0;assert(p1_sd_restore() && !memcmp(bus,old,sizeof(bus)));
    reset();quirk=1;assert(p1_sd_publish() && p1_sd_restore() && p1_sd.quirk && !p1_sd.retired);
    assert(!memcmp(bus,old,sizeof(bus)));
    reset();quirk=1;deny_cbar=1;assert(p1_sd_publish() && p1_sd_restore() && p1_sd.retired);
    assert(p1_sd.route_ok && p1_sd.tlb_ok && !bus[0x81000/4] && !bus[0x81020/4] &&
        !bus[0x81024/4] && !bus[0x81028/4] && !bus[0x8102c/4] && bus[0xc04/4]==0x200ff);
    reset();quirk=2;assert(p1_sd_publish() && !p1_sd_restore() && !p1_sd.retired && p1_sd.dirty);
    reset();deny_cbar=1;bus[0x1004/4]=0x100;assert(p1_sd_publish() && p1_sd_restore());
    reset();deny_cbar=1;assert(p1_sd_publish());bus[0x81000/4]=0;assert(!p1_sd_restore() && p1_sd.conflict);
    reset();assert(p1_sd_publish());stuck=1;
    assert(!p1_sd_restore() && p1_sd.dirty && delay==100 && !bus[0x804/4]);
    reset();assert(p1_sd_publish());refuse=writes+1;
    assert(!p1_sd_restore() && p1_sd.dirty && bus[0x804/4]==P1_SD_VALID);
    reset();assert(p1_sd_publish());bus[0x804/4]^=1;
    assert(!p1_sd_restore() && p1_sd.conflict && bus[0x804/4]==(P1_SD_VALID^1));
    reset();assert(p1_sd_publish());bus[0x808/4]=0x80000053;bus[0xc08/4]=1;
    assert(!p1_sd_restore() && p1_sd.conflict && bus[0x808/4]==0x80000053);
    reset();assert(p1_sd_publish());bus[0x81058/4]=2;bus[0x48/4]=1;bus[0x54/4]=0x5a1;
    assert(p1_sd_restore() && p1_sd.fsr==2 && !bus[0x81058/4] && bus[0x48/4]==1 && p1_sd.syndrome==0x5a1);
    reset();interfere=1;
    assert(!p1_sd_publish() && p1_sd.conflict && p1_sd.where==8);interfere=0;
    assert(p1_sd_restore() && !memcmp(bus,old,sizeof(bus)));
    const uint32_t failures[][2]={{0,1},{0,8},{0x20,0},{0x20,0x48000000},{0x24,0x60000000},
        {0x24,0x60380038},{0x24,0x50000038},{0x28,0},{0x800,0x800005a1},{0x800,0x800305a0},
        {0x24,0x60000001},{0x20,0x48000001}};
    for(unsigned i=0;i<sizeof(failures)/sizeof(failures[0]);i++) {
        reset();bus[failures[i][0]/4]=failures[i][1];assert(!p1_sd_publish() && !writes && p1_sd_restore());
    }
    reset();bus[0x81000/4]|=1;bus[0x82058/4]=2;bus[0x837f4/4]=1;
    assert(p1_sd_publish() && p1_sd.context==4 && p1_sd_restore());
}
static void protocol(const char *path) {
    FILE *file=fopen(path,"rb");assert(file);
    uint8_t msg[40],response[100]={0};struct p1_rpc_plan q={0};
    uint32_t pid=P1_RPC_PID;
    struct p1_rpc_arg a[4]={{&pid,4}};
    assert(fread(msg,1,40,file)==40 && fread(expected,1,4096,file)==4096);
    assert(p1_rpc_encode(&q,data,1,1,P1_RPC_SC(0,1,0),a,true));
    assert(!memcmp(msg,q.message,40) && !memcmp(expected,data,4096));
    assert(p1_rpc_result(&q,data,a) && q.offset[0]==512);
    assert(!p1_rpc_encode(&q,data,1,1,P1_RPC_SC(0,2,0),a,true));
    assert(!p1_rpc_encode(&q,data,1,1,1,a,false));
    assert(!p1_rpc_encode(&q,data,0,1,0,NULL,false));
    assert(!p1_rpc_encode(&q,data,1,1,P1_RPC_SC(0,4,1),a,false));
    assert(!p1_rpc_encode(&q,data,1,1,P1_RPC_SC(0,1,0),NULL,true));
    uint32_t in[4]={123,0,62000,256},back[4]={0};
    uint8_t request[256]={0};
    static uint8_t bulk[62000];
    for(unsigned i=0;i<sizeof(bulk);i++) bulk[i]=(uint8_t)i;
    struct p1_rpc_arg z[]={{in,16},{bulk,sizeof(bulk)},{back,16},{request,256}};
    assert(p1_rpc_encode(&q,data,2,3,P1_RPC_SC(4,2,2),z,false));
    assert(fread(msg,1,40,file)==40 && fread(expected,1,65536,file)==65536 && fgetc(file)==EOF);fclose(file);
    assert(!memcmp(msg,q.message,40) && !memcmp(expected,data,65536));
    memset(data,0xff,160);data[q.offset[2]]=27;data[q.offset[3]]=57;
    assert(p1_rpc_result(&q,data,z) && back[0]==27 && request[0]==57);
    z[3].bytes=257;assert(!p1_rpc_result(&q,data,z));
    z[1].bytes=0xffffffff;assert(!p1_rpc_encode(&q,data,3,3,P1_RPC_SC(4,2,2),z,false));
    assert(p1_rpc_encode(&q,data,3,3,P1_RPC_SC(3,0,0),NULL,false) && q.span==4096);
    struct p1_rpc_mailbox box={0};int32_t status;
    assert(p1_rpc_arm(&box,q.tag) && !p1_rpc_arm(&box,q.tag));
    for(unsigned i=0;i<=100;i++)if(i!=16)p1_rpc_deliver(&box,response,i);
    assert(box.bad==100 && !p1_rpc_consume(&box,&status));
    p1_sle(response,q.tag^4096,8);p1_rpc_deliver(&box,response,16);
    p1_sle(response,q.tag^1,8);p1_rpc_deliver(&box,response,16);
    assert(box.foreign==2 && !p1_rpc_consume(&box,&status));
    p1_sle(response,q.tag&~3ull,8);p1_sle(response+8,(uint32_t)-5,4);
    p1_rpc_deliver(&box,response,16);p1_rpc_deliver(&box,response,16);
    assert(p1_rpc_consume(&box,&status) && status==-5 && box.accepted==1 && box.late==1);
    assert(p1_rpc_arm(&box,q.tag+4096));box.quarantined=true;
    p1_sle(response,q.tag+4096,8);p1_rpc_deliver(&box,response,16);
    assert(!p1_rpc_consume(&box,&status) && !p1_rpc_arm(&box,q.tag+8192) && box.late==2);
    p1_sle(response,P1_RPC_NOTIFY,8);p1_rpc_deliver(&box,response,16);
    assert(box.notifications==1);
}
int main(int argc,char **argv) {
    assert(argc==2);mapping();protocol(argv[1]);
    puts("SDSP exact SID, 16 pages, 12 refusals, 14 write faults, quarantine, attach/next2 packets passed");
}
