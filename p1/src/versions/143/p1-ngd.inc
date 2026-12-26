/* Raphael cell 1. Register messaging only. Offsets, SRC_REFERRED_USER,
 * SAT_MAGIC, timeouts and interrupt ordering: MiCode slim-msm{-ngd}.c,
 * Linux qcom-ngd-ctrl.c and the Vayu J2-J4 register transport. The evidence
 * gate in ngd_inputs.py checks the selected DT, revision and wire format. */
enum {
    P1_NGD_CFG=0, P1_NGD_STATUS=4, P1_NGD_RXQ=8, P1_NGD_EN=16,
    P1_NGD_STAT=20, P1_NGD_CLR=24, P1_NGD_TX=48, P1_NGD_RX=112
};
#define P1_NGD_EVENTS 0xff000000u
#define P1_NGD_INT_EN 0xfe000000u
#define P1_NGD_ERRORS ((1u<<25)|(1u<<26)|(1u<<27)|(1u<<29))
#define P1_NGD_RX_READY (1u<<30)
#define P1_NGD_SENT (1u<<31)
enum p1_ngd_result {
    P1_NGD_OK, P1_NGD_MAP, P1_NGD_SERVICE, P1_NGD_REV, P1_NGD_BUSY, P1_NGD_VERIFY,
    P1_NGD_IO, P1_NGD_EVENT, P1_NGD_LENGTH, P1_NGD_MASTER_TIMEOUT, P1_NGD_TX_TIMEOUT,
    P1_NGD_ADDR_TIMEOUT, P1_NGD_RESTORE
};

struct p1_ngd_session {
    vm_offset_t reg;
    uint32_t peer, port, version, status, cfg, rxq, enabled, pending;
    uint32_t writes, events, received, final_status;
    bool inspected, started, master, report, sent, address, restored, lost;
};

/* Never touch the block before a successful ACTIVE transaction or after
 * service removal. Lock for one MMIO batch only, never across a sleep. */
static bool
p1_ngd_granted(struct p1_ngd_session *s)
{
    if (!p1_slim.lost && s->peer && s->port && p1_slim.peer==s->peer &&
        p1_slim.server==s->port && (p1_slim.transaction==2 || (p1_slim_mode==10 && p1_slim.transaction%3==2)) && p1_slim.request==P1_SLIM_POWER &&
        p1_slim.answered && !p1_slim.waiting && !p1_slim.result && !p1_slim.error) return true;
    s->lost=true;
    return false;
}

static void
p1_ngd_put(struct p1_ngd_session *s, unsigned offset, uint32_t v)
{
    wr(s->reg+offset,v);
    ++s->writes;
    settle();
}

static unsigned
p1_ngd_begin(struct p1_ngd_session *s, vm_offset_t base)
{
    if (!p1_ngd_granted(s)) return P1_NGD_SERVICE;
    s->version=rd(base)>>16;
    if (s->version!=0x202) return P1_NGD_REV;
    s->reg=base+0x1000u;
    s->status=rd(s->reg+P1_NGD_STATUS);
    s->cfg=rd(s->reg+P1_NGD_CFG);
    s->rxq=rd(s->reg+P1_NGD_RXQ);
    s->enabled=rd(s->reg+P1_NGD_EN);
    s->pending=rd(s->reg+P1_NGD_STAT);
    if (s->status==0xffffffffu || s->cfg==0xffffffffu || s->rxq==0xffffffffu ||
        s->enabled==0xffffffffu || s->pending==0xffffffffu) return P1_NGD_IO;
    s->inspected=true;
    if (s->status!=0x40cu || s->cfg || s->enabled || s->pending) return P1_NGD_BUSY;
    s->started=true;
    p1_ngd_put(s,P1_NGD_EN,P1_NGD_INT_EN);
    p1_ngd_put(s,P1_NGD_RXQ,s->rxq|0x10000u);
    if (rd(s->reg+P1_NGD_EN)!=P1_NGD_INT_EN || rd(s->reg+P1_NGD_RXQ)!=(s->rxq|0x10000u))
        return P1_NGD_VERIFY;
    p1_ngd_put(s,P1_NGD_CFG,1);
    return rd(s->reg+P1_NGD_CFG)==1 ? P1_NGD_OK : P1_NGD_VERIFY;
}

/* Process exactly the observed bits. TX errors win over simultaneous
 * TX_SENT. Read a complete RX frame before acknowledging it, with no logs
 * of message contents and no writes to any device on the bus. */
static unsigned
p1_ngd_drain(struct p1_ngd_session *s, uint32_t *observed, uint32_t words[8])
{
    if (!p1_ngd_granted(s)) return P1_NGD_SERVICE;
    uint32_t stat=rd(s->reg+P1_NGD_STAT);
    if (stat & ~P1_NGD_EVENTS) return P1_NGD_IO;
    s->events|=stat;
    *observed=stat;
    bool bad=false;
    if (stat & P1_NGD_RX_READY) {
        uint32_t first=words[0]=rd(s->reg+P1_NGD_RX);
        unsigned length=first & 31u;
        bad=length<2 || first==0xffffffffu;
        for (unsigned i=1; !bad && i<(length+3)/4; ++i) words[i]=rd(s->reg+P1_NGD_RX+4*i);
        ++s->received;
    }
    if (stat) p1_ngd_put(s,P1_NGD_CLR,stat);
    if (stat & P1_NGD_ERRORS) return P1_NGD_EVENT;
    if (bad) return P1_NGD_LENGTH;
    return P1_NGD_OK;
}

#include "p1-tavil.inc"
#include "p1-codec-reset.inc"

static unsigned
p1_ngd_event(struct p1_ngd_session *s)
{
    uint32_t words[8]={0},stat=0;
    unsigned rc=p1_ngd_drain(s,&stat,words);
    if (rc) return rc;
    bool master=(stat & P1_NGD_RX_READY) && ((words[0]>>5)&7)==6 && ((words[0]>>8)&255)==0;
    if (stat & P1_NGD_SENT) {
        if (!s->report) return P1_NGD_EVENT;
        s->sent=true;
    }
    if (master && !s->report) {
        s->master=true;
        /* rl=8-1, MT=6, MC=1, LA=0xff, followed by d9 c5 01 01.
         * MMIO words are little endian. Padding in the last word is zero. */
        p1_ngd_put(s,P1_NGD_TX,7u|(6u<<5)|(1u<<8)|(255u<<16)|(217u<<24));
        p1_ngd_put(s,P1_NGD_TX+4,197u|(1u<<8)|(1u<<16));
        s->report=true;
    }
    if (s->sent) {
        s->final_status=rd(s->reg+P1_NGD_STATUS);
        if (s->final_status==0xffffffffu) return P1_NGD_IO;
        s->address=(s->final_status & 2u)!=0;
    }
    return P1_NGD_OK;
}

static unsigned
p1_ngd_finish(struct p1_ngd_session *s, unsigned code)
{
    if (!s->started) return code;
    if (!p1_ngd_granted(s)) return P1_NGD_SERVICE;
    p1_ngd_put(s,P1_NGD_CFG,s->cfg);
    p1_ngd_put(s,P1_NGD_EN,s->enabled);
    p1_ngd_put(s,P1_NGD_RXQ,s->rxq);
    s->restored=rd(s->reg+P1_NGD_CFG)==s->cfg && rd(s->reg+P1_NGD_EN)==s->enabled &&
        rd(s->reg+P1_NGD_RXQ)==s->rxq;
    return s->restored ? code : P1_NGD_RESTORE;
}

static bool
p1_ngd_capability(uint32_t peer, uint32_t port, unsigned *codec_reads)
{
    struct p1_ngd_session s={.peer=peer,.port=port};
    uint64_t t0=now_us();
    vm_offset_t base=ml_io_map_unmappable(0x171c0000u,0x4000u,VM_WIMG_IO);
    unsigned code=P1_NGD_MAP;
    if (base) {
        lck_mtx_lock(&p1_slim_lock);
        code=p1_ngd_begin(&s,base);
        lck_mtx_unlock(&p1_slim_lock);
        uint64_t since=now_us();
        while (code==P1_NGD_OK && !s.address) {
            unsigned timeout=!s.report?1000000:!s.sent?100000:200000;
            if (now_us()-since>=timeout) {
                code=!s.report?P1_NGD_MASTER_TIMEOUT:!s.sent?P1_NGD_TX_TIMEOUT:P1_NGD_ADDR_TIMEOUT;
                break;
            }
            bool submitted=s.report, completed=s.sent;
            lck_mtx_lock(&p1_slim_lock);
            code=p1_ngd_event(&s);
            lck_mtx_unlock(&p1_slim_lock);
            if (submitted!=s.report || completed!=s.sent) since=now_us();
            if (code==P1_NGD_OK && !s.address) sleep_ms(1);
        }
        if (code==P1_NGD_OK && s.address && p1_slim_mode>=5) {
            if (p1_slim_mode>=7 && p1_slim_mode<=10) *codec_reads=p1_tavil_wake(&s);
            else {
                p1_tavil_pin(&s);
                *codec_reads=p1_tavil_identify(&s);
            }
        }
        lck_mtx_lock(&p1_slim_lock);
        code=p1_ngd_finish(&s,code);
        lck_mtx_unlock(&p1_slim_lock);
        ml_io_unmap(base,0x4000u);
    }
    if (p1_slim_mode==10 && (code || !s.restored || s.lost)) p1_input_path_safe=false;
    tell("P1cap: pre valid=%u version=%u status=%u cfg=%u rxq=%u en=%u pending=%u\n",
        (unsigned)s.inspected,s.version,s.status,s.cfg,s.rxq,s.enabled,s.pending);
    tell("P1cap: done code=%u rx=%u master=%u report=%u sent=%u status=%u laddr=%u events=%u writes=%u restored=%u lost=%u us=%llu\n",
        code,s.received,(unsigned)s.master,(unsigned)s.report,(unsigned)s.sent,s.final_status,(unsigned)s.address,
        s.events,s.writes,(unsigned)s.restored,(unsigned)s.lost,(unsigned long long)(now_us()-t0));
    return s.inspected;
}
