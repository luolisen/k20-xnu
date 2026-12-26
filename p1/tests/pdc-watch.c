/* Real PDC state machine and wire encoder, synthetic bounded QRTR peer only. */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <strings.h>
#include <stdlib.h>
#include "p1-registration.h"
static uint64_t clock_us;
static uint64_t now_us(void){return clock_us;}
static struct p1_reg p1_rf;
static bool p1_rf_peer_failed,qrtr_peer_known=true;
static uint32_t qrtr_peer=7;
static int raphael_sim_slot=2,raphael_sim_state=4,raphael_modem_mode=1;
static int raphael_spn_app_type(void){return raphael_sim_state==4?2:0;}
static void p1_rail_sample(unsigned n){assert(n==2 || n==3);}
struct hakios_qrtr_port { int open; };
static struct hakios_qrtr_port client;
#define QRTR_CONTROL 0xfffffffeu
static unsigned sends,error_send,logs=1;
static struct hakios_qrtr_port *qrtr_open(void (*rx)(void*,uint32_t,uint32_t,const void*,size_t),
        void (*server)(void*,bool,uint32_t,uint32_t,uint32_t,uint32_t,uint32_t),void *arg){
    assert(rx && server && !arg && !client.open);client.open=1;return &client;
}
static int qrtr_lookup(struct hakios_qrtr_port *port,unsigned service,unsigned vers,unsigned instance){
    assert(port==&client && port->open && service==36 && vers==1 && !instance);return 0;
}
static void qrtr_close(struct hakios_qrtr_port *p){assert(p==&client && p->open);p->open=0;}
static int qrtr_send(struct hakios_qrtr_port *p,uint32_t node,uint32_t remote,const void *ptr,size_t n);
#define printf(...) ((void)(logs?printf(__VA_ARGS__):0))
#include "p1-pdc.inc"
#include "p1-pdc-watch.inc"
#undef printf
static int qrtr_send(struct hakios_qrtr_port *p,uint32_t node,uint32_t remote,const void *ptr,size_t n){
    assert(p==&client && p->open && node==7 && remote==13 && !p1_pd.pending);
    const uint8_t *b=ptr;assert(n>=21 && n<=277 && b[0]==0 && p1_pd16(b+5)==n-7);
    assert(p1_pd16(b+1)==++sends);
    unsigned msg=p1_pd16(b+3);
    if(!p1_pd.finished){assert(msg==34 || msg==36 || msg==40);return 0;}
    assert(p1_rf.test==1 && p1_rf.mode==1 && raphael_modem_mode==1);
    unsigned i=p1_pd.watch.step;
    assert(i<6 && msg==(i<4?34:36) && n==((i==2 || i==3)?28:21));
    assert(p1_pd32(b+(i<4?17:10))==sends && p1_pd32(b+(i<4?10:17))==(i!=0 && i!=4));
    if(n==28)assert(b[21]==17 && p1_pd32(b+24)==i-2);
    return error_send;
}
static void tick(uint64_t now){
    clock_us=now;p1_rf.last=now;
    if(p1_rf.test==1){p1_pd_tick(now);p1_pdw_step(now);}
}
static void feed(unsigned malformed){
    assert(p1_pd.pending);
    struct p1_pdc_tx *q=&p1_pd.query;
    unsigned i=p1_pd.finished?p1_pd.watch.step:p1_pd.index;
    uint8_t rsp[]={2,q->transaction&255,q->transaction>>8,q->message&255,0,7,0,2,4,0,0,0,0,0};
    uint8_t ind[96]={4,0,0,q->message&255,0,0,0,1,2,0,0,0,16,4,0};
    p1_pdword(ind+15,q->token);size_t n=19;
    if(i==0)ind[10]=16;
    else if(i<4){
        /* Sub1 is active in the early pass, pending after UIM, active
         * again on the second delayed snapshot. Include both in the last. */
        bool pending=i==3 && p1_pd.pass==2 && p1_pd.watch.round==0;
        ind[n++]=pending?18:17;ind[n++]=2;ind[n++]=0;ind[n++]=1;ind[n++]=(uint8_t)(100+i);
        if(i==3 && p1_pd.watch.round==2){
            ind[n++]=18;ind[n++]=2;ind[n++]=0;ind[n++]=1;ind[n++]=104;
        }
    }else if(i<6){
        unsigned nr=i==4?0:4;
        ind[n++]=17;ind[n++]=1+6*nr;ind[n++]=0;ind[n++]=nr;
        for(unsigned j=1;j<=nr;j++){p1_pdword(ind+n,1);n+=4;ind[n++]=1;ind[n++]=(uint8_t)(100+j);}
    }else{
        assert(!p1_pd.finished);
        p1_pdtlv(ind+n,17,512);p1_pdtlv(ind+n+7,19,8);n+=14;
    }
    ind[5]=n-7;
    /* Reject wrong sources and token, de-duplicate and accept either order. */
    p1_pd_rx(NULL,9,13,rsp,sizeof rsp);p1_pd_rx(NULL,7,9,rsp,sizeof rsp);
    ind[15]++;p1_pd_rx(NULL,7,13,ind,n);ind[15]--;
    assert(!q->response && !q->indication);
    if(malformed){p1_pd_rx(NULL,7,13,ind,n-1);return;}
    if(sends%2)p1_pd_rx(NULL,7,13,ind,n);
    p1_pd_rx(NULL,7,13,rsp,sizeof rsp);p1_pd_rx(NULL,7,13,ind,n);p1_pd_rx(NULL,7,13,rsp,sizeof rsp);
    assert(q->response && q->indication);
    if(p1_pd.finished && i==5) {
        assert(q->result.listed==(p1_pd.watch.round==0?6:14));
        assert(q->result.listed_pending==(p1_pd.watch.round==1?0:8));
    }
}
static void init(void){
    p1_rf=(struct p1_reg){.test=1,.mode=5,.phase=P1_WAIT};
    p1_rf_peer_failed=error_send=sends=0;qrtr_peer_known=1;clock_us=200000;
    raphael_sim_slot=raphael_sim_state=0;raphael_modem_mode=5;
    p1_pd_open();p1_pd_server(NULL,true,36,1,0,7,13);tick(clock_us);
    while(p1_pd.pending){feed(0);tick(clock_us+1000);}
    assert(sends==9 && p1_pd.pass==1 && !p1_pd.finished);
    raphael_sim_slot=2;raphael_sim_state=4;raphael_modem_mode=1;
    p1_rf.mode=1;p1_rf.qualified=4;p1_rf.checked=true;p1_rf.phase=P1_AUDITED;
    tick(1000000);
    while(p1_pd.pending){feed(0);tick(clock_us+1000);}
    assert(p1_pd.finished && p1_pd.watch.origin==1000000 && sends==17);
    tick(15999999);assert(!p1_pd.pending && sends==17);
}
int main(void){
    init();
    const uint64_t starts[]={16000000,46000000,91000000};
    for(unsigned round=0;round<3;round++){
        tick(starts[round]);
        for(unsigned j=0;j<6;j++){
            assert(p1_pd.watch.step==j);feed(0);tick(clock_us+2000);
        }
        assert(p1_pd.watch.round==round+1 && p1_pd.watch.pairs==6*(round+1));
    }
    tick(200000000);assert(!p1_pd.pending && sends==35);p1_pd_close();
    assert(!p1_pd.watch.pairs && !p1_pd.next[3].length && !p1_pd.ids[3].length);
    logs=0;
    for(int i=0;i<16;i++){
        init();
        switch(i){
        case 0:p1_rf_peer_failed=1;break;
        case 1:p1_rf.closing=true;break;
        case 2:raphael_sim_state=0;break;
        case 3:raphael_sim_slot=1;break;
        case 4:p1_rf.mode=0;break;
        case 5:raphael_modem_mode=0;break;
        case 6:qrtr_peer_known=0;break;
        case 7:p1_pd_server(NULL,false,36,1,0,7,13);break;
        case 8:p1_rf.checked=false;break;
        case 9:p1_rf.qualified=0;break;
        case 10:p1_pd.seq=65535;break;
        case 11:tick(16000000);tick(p1_pd.limit);break;
        case 12:tick(16000000);feed(1);break;
        case 13:error_send=1;break;
        case 14:tick(20000000);break;
        case 15:p1_rf.last=12000000;p1_pdw_step(16000000);break;
        }
        tick(16000001);
        assert(p1_pd.watch.aborted && !p1_pd.pending && sends==(i>=11 && i<=13?18u:17u));
        unsigned prior=sends;tick(92000000);assert(sends==prior);p1_pd_close();
    }
    init();p1_rf.test=2;tick(16000000);assert(sends==17);p1_pd_close();
    puts("PASS 17 startup, 18 delayed queries, 16 fail-closed cases");
}
