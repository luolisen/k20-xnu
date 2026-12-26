/* Called only after the master exchange has completed. No pin, regulator
 * or codec writes during discovery. The two EAs and pin page are verified by tavil_bus.py.
 * Use the SLIMbus manager, never assume a previously assigned address. */
static const uint8_t p1_tavil_ea[2][6]={{0,1,0x50,2,0x17,2},{0,0,0x50,2,0x17,2}};
enum { P1_T_OK, P1_T_ABSENT, P1_T_LOST, P1_T_BUSY, P1_T_EVENT,
       P1_T_LENGTH, P1_T_TIMEOUT, P1_T_MISMATCH, P1_T_PAGE, P1_T_SKIP };
struct p1_tavil_request {
    unsigned index, tid, la, value, code;
    bool issued, sent, replied;
};

static void
p1_tavil_pin(struct p1_ngd_session *s)
{
    const uint32_t page=0x03000000u+0x00d00000u+143u*0x1000u;
    vm_offset_t map=ml_io_map_unmappable(page & ~0x3fffu,0x4000u,VM_WIMG_IO);
    unsigned cfg=0, io=0, irq=0, ok=0;
    if (map) {
        vm_offset_t pin=map+(page & 0x3fffu);
        lck_mtx_lock(&p1_slim_lock);
        if (p1_ngd_granted(s)) {
            cfg=rd(pin);io=rd(pin+4);irq=rd(pin+8);
            ok=cfg!=0xffffffffu && io!=0xffffffffu && irq!=0xffffffffu;
        }
        lck_mtx_unlock(&p1_slim_lock);
        ml_io_unmap(map,0x4000u);
    }
    tell("P1tavil: pin valid=%u cfg=%u io=%u irq=%u writes=0\n",ok,cfg,io,irq);
}

static unsigned
p1_tavil_send(struct p1_ngd_session *s, struct p1_tavil_request *q)
{
    if (!p1_ngd_granted(s)) return P1_T_LOST;
    uint32_t status=rd(s->reg+P1_NGD_STATUS);
    if (!s->address || !s->sent || !s->master || status==0xffffffffu || !(status&2u) ||
        rd(s->reg+P1_NGD_CFG)!=1 || rd(s->reg+P1_NGD_EN)!=P1_NGD_INT_EN || rd(s->reg+P1_NGD_STAT))
        return P1_T_BUSY;
    if (q->issued || q->index>6 || q->tid!=q->index) return P1_T_SKIP;
    if (q->index<2) {
        const uint8_t *ea=p1_tavil_ea[q->index];
        p1_ngd_put(s,P1_NGD_TX,10u|(2u<<5)|(13u<<8)|(255u<<16)|(q->tid<<24));
        p1_ngd_put(s,P1_NGD_TX+4,ea[0]|((uint32_t)ea[1]<<8)|((uint32_t)ea[2]<<16)|((uint32_t)ea[3]<<24));
        p1_ngd_put(s,P1_NGD_TX+8,ea[4]|((uint32_t)ea[5]<<8));
    } else {
        /* Page selector, then the four read-only CHIP_ID bytes. No page
         * selection write. All transfers request one byte (slice 0). */
        if (!q->la || q->la>=255) return P1_T_SKIP;
        unsigned reg=q->index==2?0u:0x21u+(q->index-3u);
        unsigned ec=((0x800u+reg)<<4)|8u;
        p1_ngd_put(s,P1_NGD_TX,6u|(0x60u<<8)|(q->la<<16)|(q->tid<<24));
        p1_ngd_put(s,P1_NGD_TX+4,ec);
    }
    q->issued=true;
    return P1_T_OK;
}

static unsigned
p1_tavil_receive(struct p1_ngd_session *s, struct p1_tavil_request *q)
{
    uint32_t words[8]={0},stat=0;
    unsigned rc=p1_ngd_drain(s,&stat,words);
    if (rc) return rc==P1_NGD_SERVICE?P1_T_LOST:rc==P1_NGD_LENGTH?P1_T_LENGTH:P1_T_EVENT;
    if (stat&P1_NGD_SENT) q->sent=true;
    if (!(stat&P1_NGD_RX_READY)) return P1_T_OK;
    const uint8_t *b=(const uint8_t *)words;
    unsigned n=b[0]&31u,mt=b[0]>>5;
    if (n<4) return P1_T_LENGTH;
    if (b[3]!=q->tid || q->replied) return P1_T_MISMATCH;
    if (q->index<2) {
        if (n!=11 || mt!=6 || b[1]!=14) return P1_T_MISMATCH;
        const uint8_t missing[6]={0};
        bool absent=!memcmp(b+4,missing,6);
        if (!absent && memcmp(b+4,p1_tavil_ea[q->index],6)) return P1_T_MISMATCH;
        q->value=absent?255:b[10];
    } else {
        if (n!=5 || mt || b[1]!=0x64) return P1_T_MISMATCH;
        q->value=b[4];
    }
    q->replied=true;
    return P1_T_OK;
}

static void
p1_tavil_xfer(struct p1_ngd_session *s, struct p1_tavil_request *q)
{
    lck_mtx_lock(&p1_slim_lock);
    q->code=p1_tavil_send(s,q);
    lck_mtx_unlock(&p1_slim_lock);
    uint64_t start=now_us();
    while (!q->code && !(q->sent && q->replied)) {
        if (now_us()-start>=100000u) {
            q->code=P1_T_TIMEOUT;
            break;
        }
        lck_mtx_lock(&p1_slim_lock);
        q->code=p1_tavil_receive(s,q);
        lck_mtx_unlock(&p1_slim_lock);
        if (!q->code && !(q->sent && q->replied)) sleep_ms(1);
    }
    if (!q->code && q->index<2 && (q->value==255 || !q->value)) q->code=P1_T_ABSENT;
}

#include "p1-wcd.inc"

/* A request with a negative answer is complete. A timeout, missing ACK,
 * unexpected reply or service failure ends all further operations. */
static unsigned
p1_tavil_identify(struct p1_ngd_session *controller)
{
    struct p1_ngd_session s=*controller;
    s.writes=s.events=s.received=0;
    unsigned addr[2]={255,255}, reads=0, good=0, page=256, identity=0, rc=0;
    for (unsigned i=0;i<7;i++) {
        if (i==2 && (addr[0]==255 || addr[1]==255 || addr[0]==addr[1])) {
            rc=addr[0]==addr[1] && addr[0]!=255 ? P1_T_MISMATCH : P1_T_ABSENT;
            break;
        }
        struct p1_tavil_request q={.index=i,.tid=i,.la=addr[0]};
        p1_tavil_xfer(&s,&q);
        rc=q.code;
        if (i<2) {
            if (rc==P1_T_OK) addr[i]=q.value;
            tell("P1tavil: query part=%u code=%u issued=%u sent=%u reply=%u la=%u\n",i,rc,
                (unsigned)q.issued,(unsigned)q.sent,(unsigned)q.replied,addr[i]);
            if (rc==P1_T_ABSENT) continue;
        } else {
            reads+=(unsigned)q.issued;
            if (!rc) {
                ++good;
                if (i==2) {
                    page=q.value;
                    if (page) rc=P1_T_PAGE;
                } else identity|=q.value<<((i-3)*8);
            }
        }
        if (rc) break;
    }
    controller->lost|=s.lost;
    bool known=!rc && good==5 && (identity & ~1u)==0x01080000u;
    tell("P1tavil: done code=%u reads=%u good=%u page=%u id=%u known=%u bus_writes=%u events=%u codec_writes=0\n",
        rc,reads,good,page,identity,(unsigned)known,s.writes,s.events);
    if ((p1_slim_mode==8 || p1_input_mode()) && known && identity==0x01080001u && !s.lost) {
        p1_wcd_probe(&s,addr[0],addr[1],identity,good,page);
        controller->lost|=s.lost;
    }
    return reads;
}
