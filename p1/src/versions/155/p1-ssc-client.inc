/* Isolated SSC client on the sensor-only QRTR edge. One ephemeral port
 * per data type, separate ports for streams. A nameless lookup response
 * can never be attributed to a different request by arrival order. */
#include "p1-ssc-wire.h"
#define P1_SSC_BASE_PORT 0x4000u
#define P1_SSC_PORTS (P1_SSC_TYPES+3u)
struct p1_ssc_port {
    struct p1_uid source;
    struct p1_ssc_observation seen;
    unsigned type,indications,bad,foreign,late;
    uint16_t txn,result,error,stop_txn,stop_result,stop_error;
    uint64_t client;
    bool open,has_client,reply,client_reply,stop_reply,closed,sent,stop_sent;
};
static LCK_MTX_DECLARE(p1_ssc_lock,&adsp_lock_group);
static struct {
    bool enabled,lost;
    uint32_t peer,port,unexpected;
    struct p1_ssc_port clients[P1_SSC_PORTS];
} p1_ssc;

static void
p1_ssc_event(const struct qrtr_header *h,const struct qrtr_control *c)
{
    if (!p1_ssc.enabled || !h->from_node || h->from_node==QRTR_US || h->from_node>=QRTR_CONTROL) return;
    lck_mtx_lock(&p1_ssc_lock);
    if (c->command==QRTR_HELLO) {
        if (p1_ssc.peer) p1_ssc.lost=true;
        else p1_ssc.peer=h->from_node;
    } else if (h->from_node==p1_ssc.peer) {
        if (c->command==QRTR_BYE) p1_ssc.lost=true;
        if ((c->command==QRTR_NEW_SERVER || c->command==QRTR_DEL_SERVER) &&
            h->size>=sizeof(*c) && c->words[2]==p1_ssc.peer) {
            unsigned addr=c->words[3];
            if (c->command==QRTR_NEW_SERVER && c->words[0]==0x190 && c->words[1]==1) {
                if (!addr || addr>=QRTR_CONTROL || (p1_ssc.port && p1_ssc.port!=addr)) p1_ssc.lost=true;
                else p1_ssc.port=addr;
            } else if (addr && addr==p1_ssc.port) p1_ssc.lost=true;
        }
    }
    lck_mtx_unlock(&p1_ssc_lock);
}
static bool
p1_ssc_receive(const struct qrtr_header *h,const uint8_t *body)
{
    if (!p1_ssc.enabled || h->type!=QRTR_DATA || h->to_node!=QRTR_US ||
        h->to_port<P1_SSC_BASE_PORT || h->to_port>=P1_SSC_BASE_PORT+P1_SSC_PORTS) return false;
    lck_mtx_lock(&p1_ssc_lock);
    struct p1_ssc_port *p=p1_ssc.clients+(h->to_port-P1_SSC_BASE_PORT);
    struct p1_ssc_packet q={0};
    if (p1_ssc.lost || h->from_node!=p1_ssc.peer || h->from_port!=p1_ssc.port || !p->open) {
        p1_ssc.unexpected++;goto out;
    }
    if (p->closed) {p->late++;goto out;}
    if (!p1_ssc_envelope(body,h->size,&q)) {p->bad++;goto out;}
    if (q.reply && !((q.txn==p->txn && !p->reply) || (q.txn==p->stop_txn && !p->stop_reply))) {
        p->foreign++;goto out;
    }
    if (q.has_client && p->has_client && p->client!=q.client) {p->foreign++;goto out;}
    if (!q.reply) {
        if (!p1_ssc_report(q.body,p->type,p->source,&p->seen)) {p->bad++;goto out;}
        p->indications++;
    } else if (q.txn==p->txn) {
        p->reply=true;p->client_reply=q.has_client;p->result=q.result;p->error=q.error;
    } else {
        p->stop_reply=true;p->stop_result=q.result;p->stop_error=q.error;
    }
    if (q.has_client) {p->client=q.client;p->has_client=true;}
out:
    lck_mtx_unlock(&p1_ssc_lock);
    return true;
}
static bool
p1_ssc_good(const struct p1_ssc_port *p)
{
    return p->sent && p->reply && p->client_reply && !p->result && !p->error && !p->bad && !p->foreign;
}
static void
p1_ssc_send(unsigned slot,unsigned message)
{
    if (slot>=P1_SSC_PORTS || p1_slpi_cancel) return;
    bool stop=message==P1_SSC_DISABLE;
    unsigned type=slot<P1_SSC_TYPES?slot:1+slot-P1_SSC_TYPES;
    struct p1_ssc_port *p=p1_ssc.clients+slot;
    uint16_t txn=(uint16_t)(slot+1+(stop?P1_SSC_PORTS:0));
    uint8_t buf[96];unsigned length=0;
    lck_mtx_lock(&p1_ssc_lock);
    uint32_t peer=p1_ssc.peer,port=p1_ssc.port;
    if (!peer || !port || p1_ssc.lost || p->closed || p->open!=stop) goto out;
    if (stop) {
        if (!p->sent || p->stop_txn || slot<P1_SSC_TYPES) goto out;
        p->stop_txn=txn;
    } else {
        if (slot>=P1_SSC_TYPES) {
            const struct p1_ssc_port *query=p1_ssc.clients+type;
            if (!p1_ssc_good(query) || !query->seen.hit.named || query->seen.hit.total!=1) goto out;
            p->source=query->seen.hit.first;
        } else p->source=p1_suid;
        p->type=type;p->open=true;p->txn=txn;
    }
    length=p1_ssc_encode(buf,sizeof(buf),txn,type,message,p->source);
out:
    lck_mtx_unlock(&p1_ssc_lock);
    if (!length) return;
    int rc=qrtr_out_packet(QRTR_DATA,P1_SSC_BASE_PORT+slot,peer,port,buf,length);
    lck_mtx_lock(&p1_ssc_lock);
    if (stop) p->stop_sent=!rc;else p->sent=!rc;
    lck_mtx_unlock(&p1_ssc_lock);
}
static void
p1_ssc_close(void)
{
    for (unsigned i=0;i<P1_SSC_PORTS;i++) {
        struct p1_ssc_port *p=p1_ssc.clients+i;
        lck_mtx_lock(&p1_ssc_lock);
        uint32_t peer=p1_ssc.peer;
        bool active=p->open && !p->closed && peer && !p1_ssc.lost;
        lck_mtx_unlock(&p1_ssc_lock);
        if (!active) continue;
        uint32_t local=P1_SSC_BASE_PORT+i;
        struct qrtr_control gone={.command=QRTR_DEL_CLIENT,.words={QRTR_US,local}};
        int rc=qrtr_out_packet(QRTR_DEL_CLIENT,local,peer,QRTR_CONTROL,&gone,sizeof(gone));
        lck_mtx_lock(&p1_ssc_lock);
        p->closed=!rc;
        lck_mtx_unlock(&p1_ssc_lock);
    }
}
static void
p1_ssc_tick(unsigned tick)
{
    if (!p1_ssc.enabled) return;
    if (tick>=20 && tick<20+P1_SSC_TYPES) p1_ssc_send(tick-20,P1_SSC_ASK);
    if (tick>=96 && tick<99) p1_ssc_send(P1_SSC_TYPES+tick-96,P1_SSC_ENABLE);
    if (tick>=170 && tick<173) p1_ssc_send(P1_SSC_TYPES+tick-170,P1_SSC_DISABLE);
    if (tick==190) p1_ssc_close();
}
/* Called only after the QRTR listener has terminated. Never log a SUID,
 * setup blob, client ID, or raw sensor trace. */
static void
p1_ssc_summary(void)
{
    unsigned opened=0,closed=0;
    for (unsigned i=0;i<P1_SSC_PORTS;i++) {
        struct p1_ssc_port *p=p1_ssc.clients+i;
        if (!p->open) continue;
        const struct p1_ssc_observation *o=&p->seen;
        opened++;closed+=p->closed;
        tell("P1ssc: slot=%u type=%u sent=%u reply=%u client=%u result=%u error=%u packets=%u bad=%u foreign=%u late=%u other=%u close=%u\n",
            i,p->type,(unsigned)p->sent,(unsigned)p->reply,(unsigned)p->client_reply,p->result,p->error,
            p->indications,p->bad,p->foreign,p->late,o->other,(unsigned)p->closed);
        if (i<P1_SSC_TYPES) {
            tell("P1suid: type=%u reports=%u named=%u last_named=%u count=%u\n",i,o->reports,o->named,
                (unsigned)o->hit.named,o->hit.total);
        } else {
            tell("P1ssc: stream=%u configs=%u samples=%u changes=%u first=%llu last=%llu disable=%u reply=%u result=%u error=%u\n",
                p->type,o->configs,o->samples,o->changes,o->first_ts,o->last_ts,
                (unsigned)p->stop_sent,(unsigned)p->stop_reply,p->stop_result,p->stop_error);
            if (o->samples) tell("P1ssc: range=%u min=%d/%d/%d max=%d/%d/%d\n",p->type,
                o->min[0],o->min[1],o->min[2],o->max[0],o->max[1],o->max[2]);
        }
    }
    tell("P1ssc: peer=%u port=%u lost=%u unexpected=%u opened=%u closed=%u\n",p1_ssc.peer,p1_ssc.port,
        (unsigned)p1_ssc.lost,p1_ssc.unexpected,opened,closed);
}
