/* Serialized by QRTR's link thread. Read-only, two bounded passes: early
 * (offline/shutting down), then after UIM is ready in low power. */
#include "p1-pdc.h"
static struct {
    struct hakios_qrtr_port *port;
    uint32_t node,remote,seq,bad;
    uint64_t limit;
    unsigned pass,index;
    int mode;
    bool pending,failed,finished;
    struct p1_pdc_tx query;
    struct p1_pdc_id ids[4],early[4],next[4];
    struct {
        uint64_t origin;
        unsigned slot,round,step,pairs;
        bool in_round,aborted;
    } watch;
} p1_pd;
static void p1_pd_server(void *ctx,bool arrived,uint32_t service,uint32_t version,
                         uint32_t instance,uint32_t node,uint32_t remote){
    (void)ctx;
    if(service!=36 || !p1_pd.port)return;
    if(!arrived){
        if(p1_pd.remote && p1_pd.node==node && p1_pd.remote==remote){
            p1_pd.failed=true;p1_pd.remote=0;p1_pd.pending=false;
            printf("p1pdc: withdrawn\n");
        }
        return;
    }
    if(p1_pd.failed || p1_pd.remote || !qrtr_peer_known || node!=qrtr_peer ||
       instance || version!=1 || !remote || remote==QRTR_CONTROL)return;
    p1_pd.node=node;p1_pd.remote=remote;
    printf("p1pdc: bound service=%u version=%u instance=%u peer=1\n",service,version,instance);
}
static void p1_pd_rx(void *ctx,uint32_t node,uint32_t remote,const void *data,size_t n){
    (void)ctx;
    if(!p1_pd.pending || p1_pd.failed || !p1_pd.port || !p1_pd.remote || node!=p1_pd.node ||
       remote!=p1_pd.remote || !qrtr_peer_known || node!=qrtr_peer || now_us()>=p1_pd.limit)return;
    int rc=p1_pd.finished?p1_pdc_decode_both(&p1_pd.query,data,n,p1_pd.ids,p1_pd.next):
                           p1_pdc_decode(&p1_pd.query,data,n,p1_pd.ids);
    if(rc<0 && ++p1_pd.bad<=4)
        printf("p1pdc: rejected pass=%u step=%u length=%u\n",p1_pd.pass,p1_pd.index,(unsigned)n);
}
static void p1_pd_open(void){
    p1_pd.port=qrtr_open(p1_pd_rx,p1_pd_server,NULL);
    if(!p1_pd.port || qrtr_lookup(p1_pd.port,36,1,0)){
        p1_pd.failed=true;printf("p1pdc: lookup failed\n");
    }
}
static void p1_pd_close(void){
    if(p1_pd.port){
        if(p1_pd.watch.origin)
            printf("p1pdwatch: end rounds=%u pairs=%u aborted=%u pending=%u\n",
                   p1_pd.watch.round,p1_pd.watch.pairs,p1_pd.watch.aborted,p1_pd.pending);
        printf("p1pdc: end pass=%u finished=%u failed=%u rejected=%u pending=%u\n",
               p1_pd.pass,p1_pd.finished,p1_pd.failed,p1_pd.bad,p1_pd.pending);
        qrtr_close(p1_pd.port);
    }
    bzero(&p1_pd,sizeof(p1_pd));
}
static void p1_pd_done(bool expired){
    struct p1_pdc_tx *q=&p1_pd.query;
    unsigned i=p1_pd.index,pass=p1_pd.pass;bool ok=!expired && p1_pdc_ok(q);
    struct p1_pdc_result *r=&q->result;
    unsigned same=0,prior=0;
    if(ok && i<4){
        p1_pd.ids[i]=r->active;
        if(pass==2)p1_pd.next[i]=r->pending;
        if(pass==1)p1_pd.early[i]=r->active;
        if(pass==2)prior=p1_pdmatch(&p1_pd.early[i],r->active.bytes,r->active.length);
        for(unsigned j=0;j<i;j++)if(p1_pdmatch(&p1_pd.ids[j],r->active.bytes,r->active.length))same|=1u<<j;
    }
    printf("p1pdc: pass=%u step=%u mode=%d msg=%u kind=%u sub=%d rsp=%u err=%u ind=%u code=%u timeout=%u ok=%u active=%u pending=%u same=%u prior=%u count=%d listed=%u size=%u version=%u\n",
        pass,i,p1_pd.mode,q->message,q->kind,q->sub,q->response,q->error,q->indication,q->ind_error,expired,ok,
        ok && r->active.length,ok && r->pending.length,same,prior,ok && r->has_count?(int)r->count:-1,
        ok?r->listed:0,ok && r->has_size && r->size,ok && r->has_version);
    if(ok && i>=6 && r->has_size && r->has_version)
        printf("p1pdc-private: pass=%u step=%u bytes=%u revision=%u\n",pass,i,r->size,r->version);
    p1_pd.pending=false;p1_pd.index++;
}
static void p1_pd_tick(uint64_t now){
    if(!p1_pd.port || p1_pd.finished || p1_pd.failed || p1_rf_peer_failed ||
       p1_rf.closing || !p1_pd.remote || !qrtr_peer_known || p1_pd.node!=qrtr_peer)return;
    if(p1_pd.pending){
        struct p1_pdc_tx *q=&p1_pd.query;
        if(q->response && (q->error || q->indication))p1_pd_done(false);
        else if(now>=p1_pd.limit)p1_pd_done(true);
        else return;
    }
    int mode=raphael_modem_mode;
    if(!p1_rf_recent(now,p1_rf.last,3500000) || p1_rf.mode!=mode)return;
    unsigned pass=(mode==5 || mode==3)?1:(mode==1 && raphael_spn_app_type() && p1_rf.qualified>=3)?2:0;
    if(!pass || pass<p1_pd.pass)return;
    if(pass!=p1_pd.pass){
        p1_pd.pass=pass;p1_pd.index=0;p1_pd.mode=mode;
        bzero(p1_pd.ids,sizeof(p1_pd.ids));
        printf("p1pdc: begin pass=%u mode=%d uim=%d slot=%d\n",pass,mode,raphael_sim_state,raphael_sim_slot);
        p1_rail_sample(pass+1);
    }
    if(p1_pd.mode!=mode){p1_pd.failed=true;return;}
    while(p1_pd.index>=6 && p1_pd.index<10 && !p1_pd.ids[p1_pd.index-6].length)p1_pd.index++;
    unsigned i=p1_pd.index;
    if(i>=10){
        if(pass==2){p1_pd.finished=true;printf("p1pdc: complete pass=2\n");}
        return;
    }
    const struct p1_pdc_id *id=i>=6?&p1_pd.ids[i-6]:NULL;
    p1_pd.seq++;
    p1_pd.query=(struct p1_pdc_tx){
        .transaction=(uint16_t)p1_pd.seq,.token=p1_pd.seq,
        .message=i<4?P1_PDC_SELECTED:i<6?P1_PDC_LIST:P1_PDC_INFO,
        .kind=(i!=0 && i!=4 && i!=6),.sub=i==2?0:i==3?1:-1};
    uint8_t message[277];size_t len=p1_pdc_encode(&p1_pd.query,id,message,sizeof message);
    if(!len || qrtr_send(p1_pd.port,p1_pd.node,p1_pd.remote,message,len)){
        p1_pd.failed=true;printf("p1pdc: send failed pass=%u step=%u\n",pass,i);return;
    }
    p1_pd.limit=now+2500000;p1_pd.pending=true;
}
