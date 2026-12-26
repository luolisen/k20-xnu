/* Isolated Raphael handset input. The routing and all analog register
 * masks are derived from the local mixer and WCD934x sources by tavil_tx.py.
 * No user-supplied addresses, gains, DMA buffers or manager frames. */
#include "p1-tavil-tx.h"

static bool
p1_tx_read(struct p1_wcd *w,unsigned reg,unsigned *out)
{
    w->reg=reg;w->mask=w->expect=0;w->actual=256;
    if (!p1_wcd_page(w,reg>>8) || !p1_wcd_byte(w,false,reg&255,&w->actual)) return false;
    *out=w->actual;
    return true;
}

static bool
p1_tx_update(struct p1_wcd *w,unsigned reg,unsigned mask,unsigned value)
{
    struct p1_wcd_step row={(uint16_t)reg,(uint8_t)mask,(uint8_t)value,0,0};
    return p1_wcd_sequence(w,&row,1,false);
}

static bool
p1_tx_hpf(struct p1_wcd *w,unsigned i,unsigned select)
{
    const uint16_t *r=p1_tx_path[i];
    if (!p1_tx_update(w,r[1],0x60,select) || !p1_tx_update(w,r[3],2,2)) return false;
    sleep_us(1000);
    return p1_tx_update(w,r[3],2,0);
}

static bool
p1_tx_post(struct p1_wcd *w,unsigned i,unsigned *hpf)
{
    const uint16_t *r=p1_tx_path[i];
    unsigned value=0;
    if (!p1_tx_read(w,r[1],&value)) return false;
    *hpf=value&0x60;
    if (*hpf!=0x40 && !p1_tx_hpf(w,i,0x40)) return false;
    if (!p1_tx_read(w,r[2],&value)) return false;
    /* This is a gain latch, even when the current value is unchanged. */
    w->expect=value;w->mask=255;
    if (!p1_wcd_byte(w,true,r[2]&255,&value) || !p1_wcd_byte(w,false,r[2]&255,&w->actual)) return false;
    if (w->actual!=value) return p1_wcd_error(w,P1_WCD_VALUE);
    ++w->checks;
    return true;
}

static bool
p1_tx_ifd_byte(struct p1_wcd *w,unsigned reg,unsigned *v,bool set)
{
    w->interface=true;w->reg=reg;w->mask=set?255:0;w->expect=set?*v:0;w->actual=256;
    if (set && !p1_wcd_byte(w,true,reg,v)) return false;
    if (!p1_wcd_byte(w,false,reg,&w->actual)) return false;
    if (set && w->actual!=*v) return p1_wcd_error(w,P1_WCD_VALUE);
    if (set) ++w->checks;
    *v=w->actual;w->interface=false;
    return true;
}

struct p1_tx_link {
    unsigned saved[10],applied,connected,acks,nacks,pre,post,removed;
};

static unsigned
p1_tx_address(unsigned i)
{
    return i<2?0x32+i:p1_tx_ifd[(i-2)/4][(i-2)%4];
}

static bool
p1_tx_manager(struct p1_wcd *w,struct p1_tx_link *link,unsigned which)
{
    uint32_t packet[3]={0};
    uint8_t *b=(uint8_t *)packet;
    unsigned tid=p1_wcd_next(w),la=w->la,status=256;
    b[2]=255;
    switch (which) {
    case 0:case 1:
        b[0]=0x47;b[1]=0x2c;b[3]=la;b[4]=7+which;b[5]=135+which;b[6]=tid;break;
    case 2:
        b[0]=0x4a;b[1]=0x21;b[3]=la&31;
        memcpy(b+4,p1_tx_def,3);b[7]=tid;b[8]=135;b[9]=136;break;
    case 3:
        b[0]=0x45;b[1]=0x24;b[3]=tid;b[4]=la;break;
    case 4:
        b[0]=0x47;b[1]=0x23;b[3]=0x80|(la&31);b[4]=tid;b[5]=135;b[6]=136;break;
    default:return p1_wcd_error(w,P1_WCD_PROFILE);
    }
    bool complete=p1_wcd_frame(w,packet,b[0]&31u,tid,&status,true);
    if (complete) {
        if (status&32u) ++link->acks;
        else ++link->nacks;
    }
    tell("P1amic: chan step=%u op=%u tid=%u reply=%u status=%u\n",
        w->stage,which,tid,(unsigned)complete,status);
    return complete && (status&32u);
}

static bool
p1_tx_connect(struct p1_wcd *w,struct p1_tx_link *link)
{
    static const uint8_t port_values[]={2,128,1,5};
    for (unsigned i=0;i<10;++i)
        if (!p1_tx_ifd_byte(w,p1_tx_address(i),&link->saved[i],false)) return false;
    /* Never displace an active port. Restore every touched IFD element
     * in reverse when the bus remains ours, including the interrupt bits. */
    if ((link->saved[5]|link->saved[9])&1u) return false;
    for (unsigned i=0;i<10;++i) {
        unsigned value=i<2?link->saved[i]|(i?1:128):port_values[(i-2)%4];
        if (!p1_tx_ifd_byte(w,p1_tx_address(i),&value,true)) return false;
        ++link->applied;
        if (i==5 || i==9) {
            if (!p1_tx_manager(w,link,link->connected)) return false;
            ++link->connected;
        }
    }
    w->stage=8;
    /* The first definition may be declined before a consumer exists.
     * Only a well-formed, explicit negative acknowledgement is recoverable. */
    if (p1_tx_manager(w,link,2)) link->pre|=1;
    if (w->rc) return false;
    if (p1_tx_manager(w,link,3)) link->pre|=2;
    return !w->rc;
}

static bool
p1_tx_restore(struct p1_wcd *w,struct p1_tx_link *link)
{
    if (w->rc) return false;
    if (link->connected) {
        if (p1_tx_manager(w,link,4)) link->removed|=1;
        if (w->rc) return false;
        if (p1_tx_manager(w,link,3)) link->removed|=2;
    }
    while (!w->rc && link->applied) {
        unsigned i=link->applied-1;
        if (!p1_tx_ifd_byte(w,p1_tx_address(i),&link->saved[i],true)) return false;
        --link->applied;
    }
    return !w->rc && (!link->connected || link->removed==3);
}

static bool
p1_tx_status(struct p1_wcd *w,unsigned when)
{
    unsigned status[4]={0};
    const unsigned reg[]={0x36,0x37,0x77,0x78};
    for (unsigned i=0;i<4;++i)
        if (!p1_tx_ifd_byte(w,reg[i],&status[i],false)) return false;
    tell("P1amic: irq phase=%u pending=%u/%u source=%u/%u\n",
        when,status[0],status[1],status[2],status[3]);
    return true;
}

/* MiCode wcd934x.c, POST_PMU. Complete the two analogue holds and
 * restore the original HPF settings on the owning worker. No delayed
 * callback survives PRE_PMD, a bus fault or a change of reader. */
struct p1_amic_start {
    struct p1_wcd *w;
    unsigned hpf[2];
    bool pending;
};

static bool
p1_amic_finish(void *arg)
{
    struct p1_amic_start *s=arg;
    struct p1_wcd *w=s->w;
    if (!s->pending || w->rc) return false;
    s->pending=false;
    if (!p1_wcd_sequence(w,p1_wcd_tx_release_hold,
        sizeof(p1_wcd_tx_release_hold)/sizeof(p1_wcd_tx_release_hold[0]),false)) return false;
    for (unsigned i=0;i<2;++i)
        if (s->hpf[i]!=0x40 && !p1_tx_hpf(w,i,s->hpf[i])) return false;
    return true;
}

static bool
p1_amic_probe(struct p1_wcd *parent,unsigned ifd)
{
    struct p1_wcd w={.bus=parent->bus,.la=parent->la,.ifd=ifd,.tid=parent->tid,.start=now_us()};
    struct p1_tx_link link={0};
    struct p1_amic_start start={.w=&w};
    unsigned stop=0;
    uint64_t post=0;
    bool pcm=false,acquired=false,released=false,unlinked=false,off=false;
    if (!p1_input_mode() || parent->page || parent->rc || parent->final_id!=0x01080001)
        return p1_wcd_error(parent,P1_WCD_PROFILE);
    w.stage=1;if (!P1_WCD_RUN(tx_mux,false)) goto done;
    w.stage=2;if (!P1_WCD_RUN(tx_voltage,false) || !P1_WCD_RUN(tx_bias_on,false)) goto done;
    sleep_us(1000);
    w.stage=3;if (!P1_WCD_RUN(tx_adc_on,false)) goto done;
    w.stage=4;
    for (unsigned i=0;i<2;++i) {
        unsigned a=0;
        if (!p1_tx_read(&w,p1_tx_path[i][0],&a)) goto done;
        unsigned power=(a>>5)&3;
        if (!p1_tx_update(&w,p1_tx_path[i][1],6,power==0?2:power==2?4:0)) goto done;
    }
    w.stage=5;if (!P1_WCD_RUN(tx_mute,false) || !P1_WCD_RUN(tx_fs,false) || !P1_WCD_RUN(tx_enable,false)) goto done;
    w.stage=6;
    for (unsigned i=0;i<2;++i) if (!p1_tx_post(&w,i,start.hpf+i)) goto done;
    post=now_us();start.pending=true;
    w.stage=7;if (!p1_tx_connect(&w,&link)) goto done;
    w.stage=9;sleep_ms(40);
    if (!P1_WCD_RUN(tx_unmute,false)) goto done;
    if (p1_slim_mode!=10) {
        while (now_us()-post<300000) sleep_ms(1);
        if (!p1_amic_finish(&start)) goto done;
    }
    w.stage=10;
    if (!p1_tx_status(&w,0)) goto done;
    if (p1_slim_mode==10 && !p1_pcm_wanted()) goto done;
    acquired=true;
    if (!p1_pcm_afe_start()) goto done;
    sleep_ms(10);
    w.stage=11;
    if (p1_tx_manager(&w,&link,2)) link.post|=1;
    if (w.rc) goto done;
    if (p1_tx_manager(&w,&link,3)) link.post|=2;
    if (w.rc || link.post!=3) goto done;
    sleep_ms(10);
    w.stage=12;
    pcm=start.pending?p1_pcm_capture(post+300000,p1_amic_finish,&start):
        p1_pcm_capture(0,NULL,NULL);
    if (w.rc || !p1_tx_status(&w,1)) goto done;
    if (pcm) w.stage=13;
done:
    stop=w.stage;
    if (acquired) released=p1_pcm_end();
    /* PRE_PMD cancels the delayed work. Restore the saved HPF while
     * the decimators still have clocks, also on a short/cancelled read. */
    if (!w.rc && start.pending && p1_slim_mode==10) {
        if (!p1_amic_finish(&start) && !w.rc) w.rc=P1_WCD_RELEASE;
    }
    if (!w.rc) {
        w.stage=14;
        unlinked=p1_tx_restore(&w,&link);
        if (!w.rc) {
            w.stage=15;
            off=P1_WCD_RUN(tx_mute,false) && P1_WCD_RUN(tx_disable,false) && P1_WCD_RUN(tx_unmute,false) &&
                P1_WCD_RUN(tx_power_idle,false) && P1_WCD_RUN(tx_release_hold,false) &&
                P1_WCD_RUN(tx_adc_off,false) && P1_WCD_RUN(tx_bias_off,false) && p1_wcd_page(&w,0);
        }
    }
    if (p1_slim_mode==10 && (!unlinked || !off || (acquired && !released))) p1_input_path_safe=false;
    tell("P1amic: bus code=%u stage=%u ifd=%u reg=%u mask=%u want=%u got=%u page=%u header=%u tid=%u\n",
        w.rc,w.stage,(unsigned)w.interface,w.reg,w.mask,w.expect,w.actual,w.page,w.last_header,w.last_tid);
    tell("P1amic: values reads=%u writes=%u pages=%u sent=%u replies=%u checks=%u commands=%u ack=%u nack=%u\n",
        w.reads,w.writes,w.pages,w.sent,w.replies,w.checks,w.commands,link.acks,link.nacks);
    tell("P1amic: end step=%u conn=%u early=%u live=%u pcm=%u closed=%u remove=%u restored=%u off=%u us=%llu\n",
        stop,link.connected,link.pre,link.post,(unsigned)pcm,(unsigned)released,link.removed,(unsigned)unlinked,
        (unsigned)off,(unsigned long long)(now_us()-w.start));
    parent->tid=w.tid;
    if (w.rc || !off) return p1_wcd_error(parent,w.rc?w.rc:P1_WCD_RELEASE);
    return true;
}
