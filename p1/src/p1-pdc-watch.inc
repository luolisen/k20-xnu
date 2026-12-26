/* Only for the low-power QRTR audit. Begin at the first pass-2 tick, then
 * recapture Selected and List only. Keep the same owner, port, sequence and
 * bounded codec; no ID or configuration contents are written to the log. */
static void p1_pdw_abort(unsigned reason){
    if(!p1_pd.watch.aborted)
        printf("p1pdwatch: abort reason=%u round=%u step=%u\n",reason,p1_pd.watch.round,p1_pd.watch.step);
    p1_pd.watch.aborted=true;
    p1_pd.pending=false;
}
static void p1_pdw_step(uint64_t now){
    if(p1_rf.test!=1 || p1_pd.watch.aborted || p1_pd.watch.round>=3)return;
    if(p1_pd.pass!=2)return;
    if(!p1_pd.watch.origin){
        if(!now || p1_pd.mode!=1 || raphael_sim_slot<1 || !raphael_spn_app_type())return;
        p1_pd.watch.origin=now;
        p1_pd.watch.slot=(unsigned)raphael_sim_slot;
        printf("p1pdwatch: anchor slot=%u mode=1\n",p1_pd.watch.slot);
    }
    /* The initial sequence owns all state until all its Info pairs finish. */
    if(!p1_pd.finished)return;
    if(!p1_pd.port || !p1_pd.remote || p1_pd.failed || p1_pd.bad || !qrtr_peer_known ||
       p1_pd.node!=qrtr_peer || p1_rf_peer_failed || p1_rf.closing || now<p1_pd.watch.origin){
        p1_pdw_abort(1);return;
    }
    uint64_t elapsed=now-p1_pd.watch.origin;
    static const uint32_t offsets[]={15000000,45000000,90000000};
    uint32_t delay=offsets[p1_pd.watch.round];
    if(raphael_modem_mode!=1 || p1_rf.mode!=1 || !raphael_spn_app_type() ||
       (unsigned)raphael_sim_slot!=p1_pd.watch.slot || !p1_rf_recent(now,p1_rf.last,3500000)){
        p1_pdw_abort(2);return;
    }
    if(elapsed<delay)return;
    if(p1_rf.phase!=P1_AUDITED || !p1_rf.checked || p1_rf.qualified<3){
        p1_pdw_abort(3);return;
    }
    unsigned round=p1_pd.watch.round+1;
    if(!p1_pd.watch.in_round){
        if(p1_pd.pending || elapsed-delay>3500000){p1_pdw_abort(4);return;}
        p1_pd.watch.in_round=true;p1_pd.watch.step=0;
        printf("p1pdwatch: begin round=%u ms=%u mode=1 uim=%d slot=%d\n",
               round,(unsigned)(elapsed/1000),raphael_sim_state,raphael_sim_slot);
    }
    if(p1_pd.pending){
        struct p1_pdc_tx *q=&p1_pd.query;
        if(!q->response || (!q->error && !q->indication)){
            if(now>=p1_pd.limit)p1_pdw_abort(5);
            return;
        }
        unsigned i=p1_pd.watch.step;
        bool ok=p1_pdc_ok(q);
        if(q->error || !q->indication || (!ok && !(i<4 && q->ind_error==16)) ||
           (i>=4 && !q->result.has_count)){p1_pdw_abort(6);return;}
        struct p1_pdc_result *r=&q->result;
        unsigned aa=0,pp=0,pa=0,ap=0;
        if(i<4){
            const struct p1_pdc_id *a=&p1_pd.ids[i],*p=&p1_pd.next[i];
            aa=p1_pdmatch(a,r->active.bytes,r->active.length);
            pp=p1_pdmatch(p,r->pending.bytes,r->pending.length);
            pa=p1_pdmatch(p,r->active.bytes,r->active.length);
            ap=p1_pdmatch(a,r->pending.bytes,r->pending.length);
            p1_pd.ids[i]=r->active;p1_pd.next[i]=r->pending;
        }
        printf("p1pdwatch: round=%u step=%u ms=%u seq=%u msg=%u kind=%u sub=%d rsp=%u err=%u ind=%u code=%u active=%u pending=%u aa=%u pp=%u pa=%u ap=%u count=%d listed=%u waiting=%u\n",
               round,i,(unsigned)(elapsed/1000),q->transaction,q->message,q->kind,q->sub,
               q->response,q->error,q->indication,q->ind_error,!!r->active.length,!!r->pending.length,
               aa,pp,pa,ap,r->has_count?(int)r->count:-1,r->listed,r->listed_pending);
        p1_pd.pending=false;p1_pd.watch.pairs++;p1_pd.watch.step++;
    }
    unsigned i=p1_pd.watch.step;
    if(i>=6){
        p1_pd.watch.in_round=false;p1_pd.watch.round++;
        printf("p1pdwatch: complete round=%u pairs=%u ms=%u\n",round,p1_pd.watch.pairs,(unsigned)(elapsed/1000));
        return;
    }
    if(!p1_pd.seq || p1_pd.seq>=65535 || now>~(uint64_t)0-2500000){p1_pdw_abort(7);return;}
    p1_pd.seq++;
    p1_pd.query=(struct p1_pdc_tx){
        .transaction=(uint16_t)p1_pd.seq,.token=p1_pd.seq,.message=i<4?P1_PDC_SELECTED:P1_PDC_LIST,
        .kind=i!=0 && i!=4,.sub=i==2?0:i==3?1:-1};
    uint8_t request[28];
    size_t len=p1_pdc_encode(&p1_pd.query,NULL,request,sizeof request);
    if(!len || qrtr_send(p1_pd.port,p1_pd.node,p1_pd.remote,request,len)){
        p1_pdw_abort(8);return;
    }
    p1_pd.limit=now+2500000;p1_pd.pending=true;
}
