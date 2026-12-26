/* Raphael WCD934x. One outstanding SLIMbus element access on a freshly
 * resolved PGD. No generic register interface and no cached logical address.
 * Register writes are dispatched only from the MiCode tables in this file. */
#include "p1-tavil-tables.h"
extern bool hakios_raphael_tavil_clock(bool, unsigned *);
enum {
    P1_WCD_OK, P1_WCD_PROFILE, P1_WCD_OWNER, P1_WCD_BUSY, P1_WCD_EVENT,
    P1_WCD_FRAME, P1_WCD_TIMEOUT, P1_WCD_PAGE, P1_WCD_MASK, P1_WCD_VALUE,
    P1_WCD_ID, P1_WCD_CLOCK, P1_WCD_RELEASE, P1_WCD_BUDGET
};
struct p1_wcd {
    struct p1_ngd_session *bus;
    uint64_t start;
    unsigned la,tid,page,reads,writes,pages,sent,replies,stage,step,checks,waits,rc;
    unsigned reg,expect,mask,actual,post_id,final_id;
    unsigned ifd,commands,last_header,last_tid;
    bool interface;
};

static bool
p1_wcd_error(struct p1_wcd *w,unsigned code)
{
    if (!w->rc) w->rc=code;
    return false;
}

/* MiCode slim-msm-ngd.c:66-73,147-159. Satellite notifications do not
 * carry a TID. They may arrive with TX/RX or between two transactions.
 * Neither can satisfy a pending request. Do not retire any pending RX,
 * TX or error bits as housekeeping before a new transfer. */
enum { P1_WCD_RECONFIG=1u<<24,P1_WCD_CHANGE=1u<<28 };
static struct {
    uint32_t observed,reconfigs,changes,between,last_bad,first_tid;
} p1_wcd_irq;
static uint32_t
p1_wcd_notices(uint32_t stat,unsigned tid,bool before)
{
    if (!p1_input_mode() || !stat) return stat;
    uint32_t notice=stat&(P1_WCD_RECONFIG|P1_WCD_CHANGE);
    p1_wcd_irq.observed|=stat;
    if (notice) {
        if (!p1_wcd_irq.first_tid) p1_wcd_irq.first_tid=tid;
        p1_wcd_irq.reconfigs+=!!(notice&P1_WCD_RECONFIG);
        p1_wcd_irq.changes+=!!(notice&P1_WCD_CHANGE);
        p1_wcd_irq.between+=before;
    }
    if (stat&~(P1_WCD_RECONFIG|P1_WCD_CHANGE|(before?0u:(P1_NGD_SENT|P1_NGD_RX_READY))))
        p1_wcd_irq.last_bad=stat;
    return stat&~notice;
}
static bool
p1_wcd_pending(struct p1_wcd *w)
{
    struct p1_ngd_session *s=w->bus;
    uint32_t stat=rd(s->reg+P1_NGD_STAT);
    if (!stat) return false;
    if (p1_wcd_notices(stat,w->tid,true)) return true;
    s->events|=stat;
    p1_ngd_put(s,P1_NGD_CLR,stat);
    return rd(s->reg+P1_NGD_STAT)!=0;
}

/* One in-flight exchange, including two- and three-word manager messages.
 * A manager NACK is a completed transaction. A transport fault ends all
 * register access, including software rollback. Physical reset is separate. */
static bool
p1_wcd_frame(struct p1_wcd *w,const uint32_t *msg,unsigned len,unsigned tid,unsigned *value,bool manager)
{
    struct p1_ngd_session *s=w->bus;
    if (w->rc) return false;
    if (!msg || !value || len<5 || len>10 || (msg[0]&31u)!=len ||
        (p1_slim_mode!=8 && !p1_input_mode()) || (manager && (!p1_input_mode() || !tid)))
        return p1_wcd_error(w,P1_WCD_PROFILE);
    if ((p1_slim_mode!=10 && now_us()-w->start>=(p1_input_mode()?20000000u:1000000u)) || w->tid>=255)
        return p1_wcd_error(w,P1_WCD_BUDGET);
    w->last_tid=tid;w->last_header=0;
    lck_mtx_lock(&p1_slim_lock);
    if (!p1_ngd_granted(s)) w->rc=P1_WCD_OWNER;
    else {
        uint32_t status=rd(s->reg+P1_NGD_STATUS);
        if (!s->master || !s->sent || !s->address || s->lost || status==0xffffffffu || !(status&2) ||
            rd(s->reg+P1_NGD_CFG)!=1 || rd(s->reg+P1_NGD_EN)!=P1_NGD_INT_EN ||
            p1_wcd_pending(w)) w->rc=P1_WCD_BUSY;
        else {
            for (unsigned i=0;i<(len+3)/4;++i) p1_ngd_put(s,P1_NGD_TX+4*i,msg[i]);
            if (manager) ++w->commands;
            else if (tid) ++w->reads;
            else ++w->writes;
        }
    }
    lck_mtx_unlock(&p1_slim_lock);
    bool sent=false,reply=false;
    uint64_t began=now_us();
    while (!w->rc) {
        if (now_us()-began>=(manager?1000000u:100000u)) return p1_wcd_error(w,P1_WCD_TIMEOUT);
        uint32_t words[8]={0},stat=0;
        lck_mtx_lock(&p1_slim_lock);
        unsigned rc=p1_ngd_drain(s,&stat,words);
        lck_mtx_unlock(&p1_slim_lock);
        stat=p1_wcd_notices(stat,w->tid,false);
        if (rc) return p1_wcd_error(w,rc==P1_NGD_SERVICE?P1_WCD_OWNER:P1_WCD_EVENT);
        if (stat&~(P1_NGD_SENT|P1_NGD_RX_READY)) return p1_wcd_error(w,P1_WCD_EVENT);
        if (stat&P1_NGD_SENT) {
            if (sent) return p1_wcd_error(w,P1_WCD_FRAME);
            sent=true;++w->sent;
        }
        if (stat&P1_NGD_RX_READY) {
            const uint8_t *b=(const uint8_t *)words;
            w->last_header=words[0]&0xffffu;
            if (!tid || reply || b[3]!=tid || (manager?
                ((b[0]>>5)!=6 || (b[0]&31u)<5 || b[1]!=0x25):(b[0]!=5 || b[1]!=0x64)))
                return p1_wcd_error(w,P1_WCD_FRAME);
            *value=b[4];reply=true;++w->replies;
        }
        if (sent && (!tid || reply)) return true;
        sleep_us(20);
    }
    return false;
}

/* IDs 0..6 were used for discovery. With only one request outstanding, an
 * ID may be reused after the corresponding TX and RX have both completed.
 * No wrap or additional request is allowed after a lost or malformed reply. */
static unsigned
p1_wcd_next(struct p1_wcd *w)
{
    if (p1_input_mode() && w->tid==254 && !w->rc && !w->bus->lost &&
        w->sent==w->reads+w->writes+w->commands && w->replies==w->reads+w->commands) w->tid=6;
    return ++w->tid;
}

/* The IFD has its own address and a flat element space. Only the PGD has
 * a page selector. Both use the byte EC format, with no TID for writes. */
static bool
p1_wcd_byte(struct p1_wcd *w,bool write,unsigned offset,unsigned *value)
{
    if (w->rc) return false;
    unsigned la=w->interface?w->ifd:w->la;
    if (!value || !la || la>=255 || (write && *value>255) ||
        (w->interface?(!p1_input_mode() || la==w->la || offset>0x1f8):offset>255))
        return p1_wcd_error(w,P1_WCD_PROFILE);
    unsigned ec=((0x800u+offset)<<4)|8u;
    unsigned tid=write?0:p1_wcd_next(w);
    uint32_t msg[]={6u|((write?0x68u:0x60u)<<8)|(la<<16)|((write?ec&255u:tid)<<24),
                    write?((ec>>8)|(*value<<8)):ec};
    unsigned before=w->writes;
    bool ok=p1_wcd_frame(w,msg,6,tid,value,false);
    if (!offset && !w->interface && w->writes!=before) ++w->pages;
    return ok;
}

static bool
p1_wcd_page(struct p1_wcd *w,unsigned page)
{
    if (w->rc) return false;
    if (w->page==page) return true;
    unsigned wanted=page,seen=256;
    if (!p1_wcd_byte(w,true,0,&wanted) || !p1_wcd_byte(w,false,0,&seen)) return false;
    if (seen!=page) {w->actual=seen;w->expect=page;w->mask=255;return p1_wcd_error(w,P1_WCD_PAGE);}
    w->page=page;
    return true;
}

static bool
p1_wcd_id(struct p1_wcd *w,unsigned *id)
{
    unsigned value=0;
    *id=0;
    if (!p1_wcd_page(w,0)) return false;
    for (unsigned i=0;i<4;++i) {
        w->reg=0x21+i;
        if (!p1_wcd_byte(w,false,w->reg,&value)) return false;
        *id|=value<<(8*i);
    }
    return *id==0x01080001u || p1_wcd_error(w,P1_WCD_ID);
}

static bool
p1_wcd_sequence(struct p1_wcd *w,const struct p1_wcd_step *rows,unsigned count,bool direct)
{
    for (unsigned i=0;i<count;++i) {
        const struct p1_wcd_step *r=&rows[i];
        w->step=i;w->reg=r->reg;w->mask=r->mask;w->expect=r->value;w->actual=256;
        if (w->rc) return false;
        if (!r->reg) {
            if (r->mask || r->value || !r->min_us || r->min_us>r->max_us || r->max_us>1100)
                return p1_wcd_error(w,P1_WCD_MASK);
            ++w->waits;sleep_us(r->min_us);
            continue;
        }
        if (!(r->reg&255) || !r->mask || (r->value&~r->mask) || r->min_us || r->max_us ||
            (direct && r->mask!=255)) return p1_wcd_error(w,P1_WCD_MASK);
        if (!p1_wcd_page(w,r->reg>>8)) return false;
        unsigned off=r->reg&255,value=r->value;
        if (!direct) {
            if (!p1_wcd_byte(w,false,off,&w->actual)) return false;
            value=(w->actual&~r->mask)|r->value;
            if (value==w->actual) {++w->checks;continue;}
        }
        if (!p1_wcd_byte(w,true,off,&value)) return false;
        /* Do not insert a read into the timed reset or power-down sequence. */
        if (!direct) {
            if (!p1_wcd_byte(w,false,off,&w->actual)) return false;
            if ((w->actual&r->mask)!=r->value) return p1_wcd_error(w,P1_WCD_VALUE);
            ++w->checks;
        }
    }
    return true;
}

#define P1_WCD_RUN(name,raw) p1_wcd_sequence(&w,p1_wcd_##name, \
    (unsigned)(sizeof(p1_wcd_##name)/sizeof(p1_wcd_##name[0])),raw)
#include "p1-amic.inc"

static void
p1_wcd_probe(struct p1_ngd_session *s,unsigned pgd,unsigned ifd,unsigned id,unsigned good,unsigned page)
{
    struct p1_wcd w={.bus=s,.la=pgd,.tid=6,.start=now_us()};
    unsigned dirty=0;
    bool clock=false,release=false,closed=false;
    if ((p1_slim_mode!=8 && !p1_input_mode()) || id!=0x01080001u || good!=5 || page || !pgd || !ifd ||
        pgd==ifd || pgd>=255 || ifd>=255 || s->lost) {w.rc=P1_WCD_PROFILE;goto done;}
    w.stage=1;if (!P1_WCD_RUN(reset,true)) goto done;
    w.stage=2;if (!p1_wcd_id(&w,&w.post_id)) goto done;
    w.stage=3;if (!P1_WCD_RUN(rate,false)) goto done;
    w.stage=4;if (!P1_WCD_RUN(defaults,false)) goto done;
    w.stage=5;if (!P1_WCD_RUN(common,false)) goto done;
    w.stage=6;if (!P1_WCD_RUN(svs,false)) goto done;
    w.stage=7;
    clock=hakios_raphael_tavil_clock(true,&dirty);
    if (!clock || dirty!=1) {w.rc=P1_WCD_CLOCK;goto done;}
    w.stage=8;if (!P1_WCD_RUN(bias,false)) goto done;
    w.stage=9;if (!P1_WCD_RUN(mclk,false)) goto done;
    w.stage=10;if (!p1_wcd_id(&w,&w.final_id)) goto done;
    if (p1_input_mode() && !p1_amic_probe(&w,ifd)) goto done;
    w.stage=11;if (!P1_WCD_RUN(stop,false)) goto done;
    w.stage=12;if (!P1_WCD_RUN(discharge,false)) goto done;
    w.stage=13;release=hakios_raphael_tavil_clock(false,&dirty);
    if (!release || dirty) {w.rc=P1_WCD_RELEASE;goto done;}
    w.stage=14;if (!P1_WCD_RUN(unsvs,false)) goto done;
    w.stage=15;if (!P1_WCD_RUN(down,true)) goto done;
    closed=true;
done:
    /* Do not try any more codec operations after a bus fault. The enclosing
     * wake transaction always asserts physical RESET before the rail release. */
    for (unsigned i=0;i<2 && dirty;++i) release=hakios_raphael_tavil_clock(false,&dirty);
    if (p1_slim_mode==10 && (w.rc || !closed || dirty || !release)) p1_input_path_safe=false;
    tell("P1wcd: stop code=%u stage=%u step=%u reg=%u mask=%u expect=%u actual=%u page=%u\n",
        w.rc,w.stage,w.step,w.reg,w.mask,w.expect,w.actual,w.page);
    tell("P1wcd: bus reads=%u writes=%u pages=%u sent=%u replies=%u checks=%u waits=%u us=%llu\n",
        w.reads,w.writes,w.pages,w.sent,w.replies,w.checks,w.waits,(unsigned long long)(now_us()-w.start));
    tell("P1wcd: end reset_id=%u clock_id=%u clock=%u release=%u dirty=%u down=%u\n",
        w.post_id,w.final_id,(unsigned)clock,(unsigned)release,dirty,(unsigned)closed);
}
#undef P1_WCD_RUN
