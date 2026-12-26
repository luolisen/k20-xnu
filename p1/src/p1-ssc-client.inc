/* Isolated SSC client on the sensor-only QRTR edge. One ephemeral port
 * per data type, separate ports for streams. A nameless lookup response
 * can never be attributed to a different request by arrival order. */
#include "p1-ssc-wire.h"
#define P1_SSC_BASE_PORT 0x4000u
#define P1_SSC_PORTS 22u
/* Keep the original seven lookups and three stream ports stable. */
static const unsigned p1_ssc_types[P1_SSC_PORTS]={0,1,2,3,4,5,6,1,2,3,7,8,4,5,7,8,9,10,11,9,10,11};
static const unsigned p1_ssc_query[P1_SSC_TYPES]={0,1,2,3,4,5,6,10,11,16,17,18};
static bool p1_is_lookup(unsigned i) {return i<7 || i==10 || i==11 || (i>=16 && i<19);}
struct p1_ssc_port {
    struct p1_uid source;
    struct p1_ssc_observation seen;
    unsigned type,indications,bad,foreign,late,faults[4];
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
#include "p1-motion-kernel.inc"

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
    if (!p1_ssc_envelope(body,h->size,&q)) {p->bad++;p->faults[0]++;goto out;}
    if (q.reply && !((q.txn==p->txn && !p->reply) || (q.txn==p->stop_txn && !p->stop_reply))) {
        p->foreign++;goto out;
    }
    if (q.has_client && p->has_client && p->client!=q.client) {p->foreign++;goto out;}
    if (!q.reply) {
        unsigned before=p->seen.samples,failure=1;
        if (!p1_ssc_report(q.body,p->type,p->source,&p->seen,&failure)) {
            p->bad++;p->faults[failure]++;goto out;
        }
        if (!p1_uid_same(p->source,p1_suid)) p1_motion_accept(p,before);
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
    unsigned type=p1_ssc_types[slot];
    struct p1_ssc_port *p=p1_ssc.clients+slot;
    unsigned active=p1_fusion_enabled?P1_SSC_PORTS:p1_motion_enabled?16u:10u;
    if (slot>=active) return;
    uint16_t txn=(uint16_t)(slot+1+(stop?active:0));
    uint8_t buf[96];unsigned length=0;
    lck_mtx_lock(&p1_ssc_lock);
    uint32_t peer=p1_ssc.peer,port=p1_ssc.port;
    if (!peer || !port || p1_ssc.lost || p->closed || p->open!=stop) goto out;
    if (stop) {
        if (!p->sent || p->stop_txn || p1_is_lookup(slot)) goto out;
        p->stop_txn=txn;
    } else {
        if (!p1_is_lookup(slot)) {
            const struct p1_ssc_port *query=p1_ssc.clients+p1_ssc_query[type];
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
/* All ten service disables use the existing transaction and reply checks.
 * Run on the sole sensor owner. No wait or send holds the receiver mutex. */
#if defined(P1_SENSOR_INSTANCE) || defined(P1_TEST_CONTINUOUS)
static bool
p1_ssc_drain(unsigned *open_streams,unsigned *answered)
{
    static const unsigned order[]={7,8,9,12,13,14,15,19,20,21};
    for (unsigned i=0;i<sizeof(order)/sizeof(*order) && !p1_slpi_cancel;i++)
        p1_ssc_send(order[i],P1_SSC_DISABLE);
    for (unsigned poll=0;poll<=50;poll++) {
        unsigned count=0,ok=0;
        lck_mtx_lock(&p1_ssc_lock);
        for (unsigned i=0;i<P1_SSC_PORTS;i++) {
            const struct p1_ssc_port *p=p1_ssc.clients+i;
            if (p1_is_lookup(i) || !p->open || !p->sent) continue;
            count++;
            if (p->stop_sent && p->stop_reply && !p->stop_result && !p->stop_error) ok++;
        }
        bool lost=p1_ssc.lost;
        lck_mtx_unlock(&p1_ssc_lock);
        *open_streams=count;*answered=ok;
        if (lost || p1_slpi_cancel || ok==count || poll==50) break;
        sleep_ms(10);
    }
    if (!p1_slpi_cancel) p1_ssc_close();
    lck_mtx_lock(&p1_ssc_lock);
    bool clean=!p1_ssc.lost && !p1_slpi_cancel && *open_streams==*answered;
    for (unsigned i=0;i<P1_SSC_PORTS;i++)
        if (p1_ssc.clients[i].open && !p1_ssc.clients[i].closed) clean=false;
    lck_mtx_unlock(&p1_ssc_lock);
    return clean;
}
#endif
static void
p1_ssc_tick(unsigned tick)
{
    if (!p1_ssc.enabled) return;
#if defined(P1_SENSOR_INSTANCE) || defined(P1_TEST_CONTINUOUS)
    if (p1_continuous && tick>=104) {p1_motion_status(tick);return;}
#endif
    if (tick>=20 && tick<27) p1_ssc_send(tick-20,P1_SSC_ASK);
    if (tick>=96 && tick<99) p1_ssc_send(7+tick-96,P1_SSC_ENABLE);
    if (p1_motion_enabled) {
        unsigned end_tick=p1_compass_enabled?P1_COMPASS_TICKS:P1_MOTION_TICKS;
        if (tick==27 || tick==28) p1_ssc_send(10+tick-27,P1_SSC_ASK);
        if (tick==90 || tick==91) p1_ssc_send(14+tick-90,P1_SSC_CHANGE);
        if (tick==99) p1_ssc_send(12,p1_fusion_enabled?P1_SSC_ENABLE:P1_SSC_CHANGE);
        if (tick==100) p1_ssc_send(13,P1_SSC_CHANGE);
        if (p1_fusion_enabled) {
            if (tick>=29 && tick<32) p1_ssc_send(16+tick-29,P1_SSC_ASK);
            if (tick>=101 && tick<104) p1_ssc_send(19+tick-101,tick==103?P1_SSC_CHANGE:P1_SSC_ENABLE);
            if (tick>=end_tick-23 && tick<end_tick-20)
                p1_ssc_send(19+tick-(end_tick-23),P1_SSC_DISABLE);
        }
        if (tick>=end_tick-30 && tick<end_tick-23) {
            static const unsigned end[]={7,8,9,12,13,14,15};
            p1_ssc_send(end[tick-(end_tick-30)],P1_SSC_DISABLE);
        }
        if (tick==end_tick-10) p1_ssc_close();
        p1_motion_status(tick);
    } else {
        if (tick>=170 && tick<173) p1_ssc_send(7+tick-170,P1_SSC_DISABLE);
        if (tick==190) p1_ssc_close();
    }
}
/* Called only after the QRTR listener has terminated. Never log a SUID,
 * setup blob, client ID, or raw sensor trace. */
static void
p1_ssc_summary(void)
{
    unsigned opened=0,closed=0;
    if (p1_motion_enabled) {
        lck_mtx_lock(&p1_ssc_lock);p1_motion.online=0;lck_mtx_unlock(&p1_ssc_lock);
    }
    for (unsigned i=0;i<P1_SSC_PORTS;i++) {
        struct p1_ssc_port *p=p1_ssc.clients+i;
        if (!p->open) continue;
        const struct p1_ssc_observation *o=&p->seen;
        opened++;closed+=p->closed;
        tell("P1ssc: slot=%u type=%u sent=%u reply=%u client=%u result=%u error=%u packets=%u bad=%u foreign=%u late=%u other=%u close=%u\n",
            i,p->type,(unsigned)p->sent,(unsigned)p->reply,(unsigned)p->client_reply,p->result,p->error,
            p->indications,p->bad,p->foreign,p->late,o->other,(unsigned)p->closed);
        if (p1_is_lookup(i)) {
            tell("P1suid: type=%u reports=%u named=%u last_named=%u count=%u\n",p->type,o->reports,o->named,
                (unsigned)o->hit.named,o->hit.total);
        } else {
            tell("P1ssc: stream=%u configs=%u samples=%u changes=%u first=%llu last=%llu disable=%u reply=%u result=%u error=%u\n",
                p->type,o->configs,o->samples,o->changes,o->first_ts,o->last_ts,
                (unsigned)p->stop_sent,(unsigned)p->stop_reply,p->stop_result,p->stop_error);
            if (p1_motion_enabled && p->type<=P1_MOTION_SOURCES) {
                tell("P1quality: type=%u unavailable=%u low=%u medium=%u high=%u missing=%u factory=%u published=%u batched=%u\n",
                    p->type,o->bins[0],o->bins[1],o->bins[2],o->bins[3],o->bins[4],o->factory,
                    p1_motion.written[p->type-1],p1_motion.batches[p->type-1]);
            } else if (p1_motion_enabled && (p->type==P1_SSC_GCAL || p->type==P1_SSC_MCAL)) {
                tell("P1cal: type=%u events=%u quality=%u flags=%u applied=%u\n",p->type,o->cal.revision,
                    o->cal.quality,o->cal.flags,p1_motion.correction[p->type-P1_SSC_GCAL].revision);
            }
            if (p1_fusion_enabled) {
                tell("P1decode: type=%u envelope=%u format=%u stamp=%u payload=%u min=%u max=%u rate=%u dri=%u present=%u trusted=%u\n",
                    p->type,p->faults[0],p->faults[1],p->faults[2],p->faults[3],
                    o->width_min,o->width_max,o->rate,o->dri,o->present,o->trusted);
                if (p1_compass_enabled && p->type<=P1_MOTION_SOURCES)
                    tell("P1initial: type=%u before=%u after=%u\n",p->type,o->initial_unreliable,o->bins[0]-o->initial_unreliable);
                if (o->trusted) tell("P1trusted: type=%u min=%d/%d/%d max=%d/%d/%d\n",p->type,
                    o->valid_min[0],o->valid_min[1],o->valid_min[2],o->valid_max[0],o->valid_max[1],o->valid_max[2]);
                if (p->type==P1_SSC_GEOMAG || p->type==P1_SSC_GAME)
                    tell("P1rot: type=%u unreliable=%u low=%u medium=%u high=%u published=%u\n",p->type,
                        o->bins[0],o->bins[1],o->bins[2],o->bins[3],p1_motion.rotated[p->type-P1_SSC_GEOMAG]);
            }
            if (o->samples) tell("P1ssc: range=%u min=%d/%d/%d max=%d/%d/%d\n",p->type,
                o->min[0],o->min[1],o->min[2],o->max[0],o->max[1],o->max[2]);
        }
    }
    tell("P1ssc: peer=%u port=%u lost=%u unexpected=%u opened=%u closed=%u\n",p1_ssc.peer,p1_ssc.port,
        (unsigned)p1_ssc.lost,p1_ssc.unexpected,opened,closed);
}
