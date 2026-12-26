#include <stdint.h>
#include <assert.h>
#include <stdarg.h>
#include <stdbool.h>
#include <string.h>
#include <stdio.h>
#include "vectors.inc"
#define LCK_MTX_DECLARE(n,g) int n
static void lck_mtx_lock(int *m) {assert(!*m);*m=1;}
static void lck_mtx_unlock(int *m) {assert(*m);*m=0;}
static void tell(const char *fmt,...) {(void)fmt;}
static bool p1_slpi_cancel,p1_motion_enabled,p1_fusion_enabled,p1_compass_enabled;
#define P1_MOTION_SIM 1
static uint64_t mach_absolute_time(void){static uint64_t t;return ++t;}
#define QRTR_CONTROL 0xfffffffeu
#define QRTR_US 1u
enum { QRTR_DATA=1,QRTR_HELLO=2,QRTR_BYE=3,QRTR_NEW_SERVER=4,QRTR_DEL_SERVER=5,QRTR_DEL_CLIENT=6 };
struct qrtr_header {uint32_t version,type,from_node,from_port,confirm,size,to_node,to_port;};
struct qrtr_control {uint32_t command,words[4];};
static int qrtr_out_packet(uint32_t,uint32_t,uint32_t,uint32_t,const void *,uint32_t);
#include "p1-ssc-client.inc"
static unsigned sent,closed;
static int qrtr_out_packet(uint32_t type,uint32_t from,uint32_t node,uint32_t port,const void *data,uint32_t n) {
    assert(!p1_ssc_lock && node==9 && (from==0x4003 || from==0x4009));
    if(type==QRTR_DEL_CLIENT) {
        const struct qrtr_control *q=data;
        assert(n==sizeof(*q) && port==QRTR_CONTROL && q->command==QRTR_DEL_CLIENT && q->words[1]==from && q->words[0]==1);
        closed++;return 0;
    }
    assert(port==12 && type==QRTR_DATA);
    if(!sent)assert(n==sizeof(ask) && !memcmp(ask,data,n));
    else if(sent==1)assert(n==sizeof(enable) && !memcmp(enable,data,n));
    else assert(n==sizeof(disable) && !memcmp(disable,data,n));
    sent++;return 0;
}
static struct qrtr_header h={.from_node=9,.from_port=12,.to_node=1,.to_port=0x4003,.type=QRTR_DATA};
static void begin(void) {
    memset(&p1_ssc,0,sizeof(p1_ssc));p1_ssc.enabled=true;sent=closed=0;h.to_port=0x4003;
    struct qrtr_control c={.command=QRTR_HELLO};
    h.size=sizeof(c);p1_ssc_event(&h,&c);
    c=(struct qrtr_control){.command=QRTR_NEW_SERVER,.words={400,1,9,12}};p1_ssc_event(&h,&c);
    p1_ssc_tick(23);assert(sent==1);
}
static void inject(const uint8_t *v,unsigned n) {h.size=n;assert(p1_ssc_receive(&h,v));}
#define INJECT(v) inject(v,sizeof(v))
static void fuzz(void) {
    struct p1_ssc_packet q;
    for(unsigned i=0;i<sizeof(match);i++)assert(!p1_ssc_envelope(match,i,&q));
    unsigned state=258317;
    for(unsigned i=0;i<65536;i++){
        uint8_t buf[256];
        state=state*1664525u+1013904223u;
        unsigned n=state>>24;
        for(unsigned k=0;k<n;k++){state=state*1664525u+1013904223u;buf[k]=(uint8_t)(state>>24);}
        if(i&1) {
            n=sizeof(sample);memcpy(buf,sample,n);
            buf[(state>>8)%n]^=(uint8_t)(1u<<(state&7));
        }
        (void)p1_ssc_envelope(buf,n,&q);
        struct p1_ssc_observation o={0};unsigned failure=0;
        struct p1_pb b={buf,n};
        (void)p1_ssc_report(b,P1_SSC_MAG,p1_suid,&o,&failure);
        (void)p1_ssc_report(b,P1_SSC_MAG,(struct p1_uid){123,456},&o,&failure);
        if(p1_ssc_envelope(buf,n,&q) && !q.reply)(void)p1_ssc_report(q.body,P1_SSC_MAG,(struct p1_uid){123,456},&o,&failure);
    }
}
int main(void) {
    struct p1_ssc_port *query=p1_ssc.clients+3,*stream=p1_ssc.clients+9;
    begin();INJECT(match);INJECT(ok);assert(p1_ssc_good(query) && query->seen.hit.total==1);
    p1_ssc_tick(98);assert(sent==2);h.to_port=0x4009;INJECT(accepted);INJECT(sample);
    assert(p1_ssc_good(stream) && stream->seen.samples==2 && stream->seen.changes==1);
    assert(stream->seen.last_ts==200 && stream->seen.first_ts==100 && stream->seen.min[0]==-1125);
    assert(stream->seen.last[0]==500 && stream->seen.last[1]==-2000 && stream->seen.last[2]==23250);
    p1_ssc_tick(172);INJECT(ended);assert(sent==3 && stream->stop_reply && !stream->stop_error);
    INJECT(duplicate);INJECT(nanval);INJECT(sample);assert(stream->bad==3 && stream->seen.samples==2);
    p1_ssc_tick(190);assert(closed==2);INJECT(sample);assert(stream->late==1);p1_ssc_summary();
    begin();INJECT(ok);INJECT(none);p1_ssc_tick(98);assert(sent==1 && query->seen.reports==1 && query->seen.named==1);
    begin();INJECT(ok);INJECT(unnamed);p1_ssc_tick(98);assert(sent==1 && query->seen.hit.total==1 && !query->seen.hit.named);
    begin();INJECT(ok);INJECT(several);p1_ssc_tick(98);assert(sent==1 && query->seen.hit.total==2);
    begin();INJECT(ok);INJECT(crossed);INJECT(missing);INJECT(pseudo);assert(query->bad==3 && !query->seen.reports);
    begin();INJECT(match);INJECT(wrong_client);INJECT(wrong_txn);assert(query->foreign==2 && !query->reply);
    begin();h.from_node++;INJECT(ok);h.from_node--;h.from_port++;INJECT(ok);h.from_port--;
    assert(p1_ssc.unexpected==2 && !query->reply);
    INJECT(ok);INJECT(match);struct qrtr_control bye={.command=QRTR_BYE};
    p1_ssc_event(&h,&bye);p1_ssc_tick(98);assert(sent==1 && p1_ssc.lost);
    begin();INJECT(ok);INJECT(match);p1_slpi_cancel=true;p1_ssc_tick(98);assert(sent==1);
    uint8_t small[95];
    assert(!p1_ssc_encode(small,sizeof(small),1,3,512,p1_suid));
    fuzz();puts("ssc port isolation, 3 commands, 2 samples, 65536 malformed inputs passed");return 0;
}
