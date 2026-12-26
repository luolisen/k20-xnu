/* Raphael SE9 NQ, address 0x28. Bootloader already holds VEN high.
 * Optional normal power cycle in p1-nq-power.inc. Retain the
 * controller's configuration. No download or raw userspace commands. Mode 4 includes one poll window.
 * MiCode nq-nci.c: nfc_read, nqx_standby_write, nfc_ioctl_power_states.
 * NCI layouts: Linux include/net/nfc/nci.h and net/nfc/nci/rsp.c.
 * Compare Vayu e7065ca6 vayu_nfc.c nfc_recv and step2, not its pin map. */
#include "p1-nci-state.h"
struct p1_nci {
    struct p1_nfc hw;
    struct p1_nci_state state;
    unsigned attempts, sent, received, io_error, phase;
    uint8_t version, maker, interfaces, ctrl_max;
    bool restored, frame_if, iso_if;
};

static bool
p1_nci_baseline(const struct p1_nfc *n)
{
    /* All bits of the 8/8 stable observations in nfc-device-177.json. */
    static const uint32_t cfg[]={1,1,1,1,512}, io[]={1,1,0,0,3};
    for (unsigned i=0;i<P1_NFC_NPINS;i++) {
        const struct p1_nfc_pin *p=&n->pin[i];
        if (!p->base || p->cfg!=cfg[i] || p->io!=io[i] || p->irq!=226) return false;
    }
    return true;
}

static bool
p1_nci_pads(const struct p1_nfc *n,bool idle)
{
    for (unsigned i=0;i<P1_NFC_NPINS;i++) {
        const struct p1_nfc_pin *p=&n->pin[i];
        uint32_t mask=(i==P1_NFC_IRQ && !idle)?~1u:~0u;
        if (!p->base || rd(p->base)!=p->cfg || ((rd(p->base+4)^p->io)&mask) ||
            rd(p->base+8)!=p->irq) return false;
    }
    return true;
}

/* One independent transaction. Only address NACK can cause a wake retry.
 * Each START is paired with STOP, including short and failed transfers. */
static bool
p1_nci_transfer(struct p1_nci *s,const uint8_t *tx,uint8_t *rx,unsigned count)
{
    const struct p1_nfc_pin *p=s->hw.pin;
    struct raphael_i2c_bus b={.sda=p[0].base,.scl=p[1].base,.cfg={p[0].cfg,p[1].cfg}};
    if ((!tx)==(!rx) || !count || count>255 || !s->restored) return false;
    for (unsigned attempt=0;attempt<(tx?3u:1u);++attempt) {
        if (!p1_nci_pads(&s->hw,tx!=NULL)) {s->io_error=RAPHAEL_I2C_BUSY;return false;}
        s->attempts++;
        bool started=raphael_i2c_start(&b);
        enum raphael_i2c_result rc=started?raphael_i2c_send(&b,(uint8_t)((0x28<<1)|(rx!=NULL))):
            RAPHAEL_I2C_BUSY;
        bool wake=(rc==RAPHAEL_I2C_NACK && tx!=NULL);
        for (unsigned i=0;!rc && i<count;i++) {
            rc=tx?raphael_i2c_send(&b,tx[i]):raphael_i2c_receive(&b,i+1<count,&rx[i]);
        }
        if (started && !raphael_i2c_stop(&b)) {rc=RAPHAEL_I2C_STRETCH;wake=false;}
        /* Release SCL then SDA even if clock stretch outlived STOP. Both
         * original latches are low and both original pads are inputs. */
        wr(b.scl,p[1].cfg);wr(b.sda,p[0].cfg);
        spin_us(5);
        s->restored=p1_nci_pads(&s->hw,false);
        s->io_error=(unsigned)rc;
        if (!s->restored) return false;
        if (tx) spin_us(1000);
        if (!rc) {if (tx) ++s->sent;return true;}
        if (!wake) break;
    }
    return false;
}

static bool
p1_nci_packet(struct p1_nci *s,uint8_t *pkt)
{
    const vm_offset_t irq=s->hw.pin[P1_NFC_IRQ].base+4;
    unsigned i=0;
    for (;i<1000 && !(rd(irq)&1);++i) spin_us(100);
    if (i==1000 || !p1_nci_transfer(s,NULL,pkt,3)) return false;
    if ((pkt[0]>>5)>3 || !pkt[2]) return false;
    if (!p1_nci_transfer(s,NULL,pkt+3,pkt[2])) return false;
    ++s->received;
    return true;
}
static bool
p1_nci_recv(struct p1_nci *s,uint8_t *pkt,unsigned first,unsigned oid)
{
    if (!p1_nci_packet(s,pkt)) return false;
    if (pkt[0]!=first || pkt[1]!=oid) return false;
    /* Log only core protocol responses, never arbitrary tag data. */
    if ((first==0x40 || first==0x60) && oid<=1 && pkt[2]<=96) {
        static const char hex[]="0123456789abcdef";
        char data[193];
        for (unsigned j=0;j<pkt[2];j++) {
            data[2*j]=hex[pkt[3+j]>>4];data[2*j+1]=hex[pkt[3+j]&15];
        }
        data[2*pkt[2]]=0;
        say("P1nci: rx=%u first=%u oid=%u size=%u body=%s\n",s->received,first,oid,(unsigned)pkt[2],data);
    }
    return true;
}

static bool
p1_nci_info(struct p1_nci *s,const uint8_t *p,unsigned n)
{
    if (!n || p[0]) return false;
    if (s->version==0x10 || s->version==0x11) {
        if (n<17 || n!=17u+p[5]) return false;
        s->interfaces=p[5];s->ctrl_max=p[9+p[5]];s->maker=p[12+p[5]];
    } else if (s->version==0x20 || s->version==0x21) {
        if (n<14) return false;
        unsigned offset=14;
        for (unsigned i=0;i<p[13];i++) {
            if (offset+2>n || offset+2u+p[offset+1]>n) return false;
            s->frame_if|=p[offset]==1;
            s->iso_if|=p[offset]==2;
            offset+=2u+p[offset+1];
        }
        if (offset!=n) return false;
        s->interfaces=p[13];s->ctrl_max=p[8];
    } else return false;
    return s->interfaces && s->ctrl_max;
}

static bool
p1_nci_core(struct p1_nci *s)
{
    static const uint8_t reset[]={0x20,0,1,0}, init1[]={0x20,1,0}, init2[]={0x20,1,2,0,0};
    uint8_t pkt[258]={0};
    s->phase=1;
    if (!p1_nci_transfer(s,reset,NULL,sizeof(reset))) return false;
    s->phase=2;
    if (!p1_nci_recv(s,pkt,0x40,0) || pkt[3]) return false;
    if (pkt[2]==3) {
        s->version=pkt[4];
        if ((s->version!=0x10 && s->version!=0x11) || pkt[5]) return false;
    } else if (pkt[2]==1) {
        s->phase=3;
        if (!p1_nci_recv(s,pkt,0x60,0) || pkt[2]<5 || pkt[2]!=5u+pkt[7] ||
            pkt[3]!=2 || pkt[4] || (pkt[5]!=0x20 && pkt[5]!=0x21)) return false;
        s->version=pkt[5];s->maker=pkt[6];
    } else return false;
    s->phase=4;
    bool newer=s->version>=0x20;
    if (!p1_nci_transfer(s,newer?init2:init1,NULL,newer?sizeof(init2):sizeof(init1))) return false;
    s->phase=5;
    if (!p1_nci_recv(s,pkt,0x40,1) || !p1_nci_info(s,pkt+3,pkt[2])) return false;
    s->phase=6;
    return true;
}
static bool p1_nq_cycle(struct p1_nci *,bool);
static void
p1_nci_probe(unsigned mode)
{
    if ((mode<2 || mode>4) || !p1_nfc_profile()) return;
    struct p1_nci s={0};
    bool stable=p1_nfc_scan(&s.hw);
    bool valid=stable && p1_nci_baseline(&s.hw);
    s.restored=valid;
    bool core=valid && (mode>=3?p1_nq_cycle(&s,mode==4):p1_nci_core(&s));
    bool idle=valid && p1_nci_pads(&s.hw,true);
    if (mode==4) {
        s.state.abi=P1_NCI_STATE_VERSION;
        s.state.core=core;s.state.version=s.version;s.state.maker=s.maker;
        s.state.interfaces=s.interfaces;s.state.max_control=s.ctrl_max;
        s.state.idle=idle;s.state.restored=s.restored;
        p1_nci_publish(&s.state);
    }
    say("P1nci: mode=%u valid=%u phase=%u attempts=%u tx=%u rx=%u io=%u restored=%u idle=%u core=%u version=%u maker=%u interfaces=%u max=%u\n",
        mode,(unsigned)valid,s.phase,s.attempts,s.sent,s.received,s.io_error,(unsigned)s.restored,(unsigned)idle,
        (unsigned)core,(unsigned)s.version,(unsigned)s.maker,(unsigned)s.interfaces,(unsigned)s.ctrl_max);
}
