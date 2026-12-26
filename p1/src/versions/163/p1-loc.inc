/* The existing WLAN/MPSS QRTR thread owns this client. Only active in
 * explicitly requested RAM runs. Never print coordinates, NMEA or a raw TLV. */
#include "p1-loc-wire.h"
enum p1_loc_phase { LOC_OFF,LOC_WAIT,LOC_REGISTER,LOC_LAUNCH,LOC_TRACK,LOC_HALT,LOC_CLEAR,LOC_DONE };
static struct {
    struct hakios_qrtr_port *port;
    uint32_t node,remote;
    uint64_t deadline,expiry,utc;
    enum p1_loc_phase phase;
    unsigned reports,lists,fixes,errors,active,started,stopped,registered,cleared,ignored;
    unsigned best,signal,tracked,engine,status;
    uint16_t tx,pending;
    bool checked,closing;
} p1_loc;
static void p1_loc_finish(void) {
    p1_loc.phase=LOC_DONE;p1_loc.pending=0;
}
static void p1_loc_end(void) {
    if (p1_loc.active) p1_loc.phase=LOC_HALT;
    else if (p1_loc.registered) p1_loc.phase=LOC_CLEAR;
    else p1_loc_finish();
}
static void p1_loc_server(void *ctx,bool up,uint32_t svc,uint32_t ver,uint32_t inst,uint32_t node,uint32_t remote) {
    (void)ctx;
    if (svc!=P1_LOC_SERVICE || ver!=2 || inst || !remote || !qrtr_peer_known || node!=qrtr_peer) return;
    if (!up && p1_loc.remote==remote && p1_loc.node==node) {
        p1_loc.remote=0;p1_loc.errors++;p1_loc_finish();
    } else if (up && !p1_loc.remote && p1_loc.phase==LOC_WAIT) {
        p1_loc.node=node;p1_loc.remote=remote;
        printf("P1loc: peer=%u port=%u version=%u instance=%u\n",node,remote,ver,inst);
    }
}
static void p1_loc_recv(void *ctx,uint32_t node,uint32_t remote,const void *data,size_t n) {
    (void)ctx;
    struct p1_loc_event e;
    if (!p1_loc.port || !remote || remote!=p1_loc.remote || node!=p1_loc.node || p1_loc.phase==LOC_DONE) return;
    if (!p1_loc_parse(data,n,&e)) {p1_loc.ignored++;return;}
    if (e.kind==2) {
        if (!p1_loc.pending || e.message!=p1_loc.pending || e.tx!=p1_loc.tx) {p1_loc.ignored++;return;}
        p1_loc.pending=0;
        bool ok=!e.result && !e.error;
        printf("P1loc: reply=%u phase=%u result=%u error=%u mode=%d\n",
            e.message,(unsigned)p1_loc.phase,(unsigned)e.result,(unsigned)e.error,raphael_modem_mode);
        if (!ok) p1_loc.errors++;
        switch(p1_loc.phase) {
            case LOC_REGISTER: p1_loc.registered=ok;p1_loc.phase=ok?LOC_LAUNCH:LOC_DONE;break;
            case LOC_LAUNCH:
                p1_loc.active=p1_loc.started=ok;p1_loc.phase=ok?LOC_TRACK:LOC_CLEAR;break;
            case LOC_HALT: p1_loc.stopped=ok;p1_loc.active=0;p1_loc.phase=LOC_CLEAR;break;
            case LOC_CLEAR: p1_loc.cleared=ok;p1_loc_finish();break;
            default: p1_loc.errors++;p1_loc_finish();break;
        }
        return;
    }
    if (e.message==P1_LOC_ENGINE) {
        p1_loc.engine=e.engine;printf("P1loc: engine=%u\n",e.engine);
    } else if (e.message==P1_LOC_SV) {
        p1_loc.lists++;
        if (e.visible>p1_loc.best) p1_loc.best=e.visible;
        if (e.signal>p1_loc.signal) p1_loc.signal=e.signal;
        if (e.tracking>p1_loc.tracked) p1_loc.tracked=e.tracking;
        if (p1_loc.lists<=3 || p1_loc.lists%10==0)
            printf("P1loc: list=%u visible=%u signal=%u tracking=%u\n",p1_loc.lists,e.visible,e.signal,e.tracking);
    } else if (e.message==P1_LOC_POS && p1_loc.active) {
        p1_loc.reports++;
        bool valid=e.valid && p1_loc.started && e.utc>p1_loc.utc && p1_loc.phase==LOC_TRACK;
        if (valid) {p1_loc.utc=e.utc;p1_loc.fixes++;}
        if (p1_loc.reports<=3 || p1_loc.status!=e.status || p1_loc.reports%10==0 || (valid && p1_loc.fixes==1))
            printf("P1loc: report=%u status=%u tech=%u used=%u acc_bits=%u coords=%u timed=%u fixes=%u\n",
                p1_loc.reports,e.status,e.tech,e.used,e.accuracy,(unsigned)e.coords,(unsigned)(e.utc!=0),p1_loc.fixes);
        p1_loc.status=e.status;
        if (e.status>1) p1_loc.closing=true;
    }
}
static void p1_loc_tick(void) {
    if (!p1_loc.checked) {
        p1_loc.checked=true;
        if (!hakios_is_raphael() || hakios_wifi_option("p1_gnss")!=1 || hakios_wifi_option("p1_rf") ||
            hakios_wifi_option("p1_rmtfs")!=1 || hakios_wifi_option("ufs_write") ||
            hakios_wifi_option("p1_wan") || hakios_wifi_option("modem") || hakios_wifi_option("p1_bus")) return;
        p1_loc.phase=LOC_WAIT;p1_loc.expiry=now_us()+90000000ull;
    }
    if (p1_loc.phase==LOC_OFF || p1_loc.phase==LOC_DONE) return;
    uint64_t now=now_us();
    if (p1_rf_peer_failed || raphael_wlan_crashed) {p1_loc.errors++;p1_loc_finish();return;}
    if (!p1_loc.port && glink.open && qrtr_peer_known && raphael_sim_started && !p1_rf.test) {
        p1_loc.port=qrtr_open(p1_loc_recv,p1_loc_server,NULL);
        if (!p1_loc.port || qrtr_lookup(p1_loc.port,P1_LOC_SERVICE,2,0)) {p1_loc.errors++;p1_loc_finish();return;}
        printf("P1loc: selected=1 low_power_only=1 nv_ram=1\n");
    }
    if (p1_loc.phase==LOC_WAIT) {
        if (p1_loc.closing || now>=p1_loc.expiry) {p1_loc_finish();return;}
        if (!p1_loc.remote || raphael_modem_mode!=1 || !p1_rf_cache.mode_at ||
            now-p1_rf_cache.mode_at>6500000ull) return;
        p1_loc.phase=LOC_REGISTER;
    }
    if (p1_loc.pending) {
        if (now<p1_loc.deadline) return;
        printf("P1loc: timeout=%u\n",(unsigned)p1_loc.pending);
        p1_loc.pending=0;p1_loc.errors++;p1_loc.closing=true;
        if (p1_loc.phase==LOC_HALT) {p1_loc.active=0;p1_loc.phase=LOC_CLEAR;}
        else if (p1_loc.phase==LOC_CLEAR) {p1_loc_finish();return;}
        else p1_loc_end();
    }
    if (p1_loc.phase<LOC_HALT && (p1_loc.closing || raphael_modem_mode!=1 ||
        !p1_rf_cache.mode_at || now-p1_rf_cache.mode_at>6500000ull)) p1_loc_end();
    uint16_t msg;
    switch (p1_loc.phase) {
        case LOC_REGISTER: case LOC_CLEAR: msg=P1_LOC_REG;break;
        case LOC_LAUNCH: msg=P1_LOC_START;break;
        case LOC_HALT: msg=P1_LOC_STOP;break;
        default: return;
    }
    uint8_t frame[40];
    size_t n=p1_loc_request(frame,sizeof(frame),++p1_loc.tx,msg,p1_loc.phase==LOC_CLEAR);
    if (!n || qrtr_out_packet_mode(QRTR_DATA,p1_loc.port->number,p1_loc.node,p1_loc.remote,frame,(uint32_t)n,true)) {
        p1_loc.errors++;
        if (p1_loc.phase==LOC_LAUNCH || p1_loc.phase==LOC_HALT) p1_loc.phase=LOC_CLEAR;
        else p1_loc_finish();
        return;
    }
    if (msg==P1_LOC_START) p1_loc.active=1; /* includes an unacknowledged request */
    p1_loc.pending=msg;p1_loc.deadline=now+1500000ull;
    printf("P1loc: sent=%u tx=%u bytes=%u mode=%d\n",(unsigned)msg,(unsigned)p1_loc.tx,(unsigned)n,raphael_modem_mode);
}
static void p1_loc_close(void) {
    if (p1_loc.phase==LOC_OFF) return;
    if (p1_loc.port) qrtr_close(p1_loc.port);
    p1_loc.port=NULL;
    printf("P1loc: done=%u registered=%u started=%u stopped=%u cleared=%u reports=%u lists=%u best=%u signal=%u tracked=%u fixes=%u errors=%u ignored=%u\n",
        (unsigned)(p1_loc.phase==LOC_DONE),p1_loc.registered,p1_loc.started,p1_loc.stopped,p1_loc.cleared,
        p1_loc.reports,p1_loc.lists,p1_loc.best,p1_loc.signal,p1_loc.tracked,p1_loc.fixes,p1_loc.errors,p1_loc.ignored);
}
