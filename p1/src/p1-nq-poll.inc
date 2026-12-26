/* Optional one-window NCI discovery test. Map only standard poll protocols
 * seen in the reference vayu_nfc.c step3. Use passive A/B/F from the OEM
 * 0x4f mask, one OEM 500 ms period. Never select, read, emulate or write
 * a tag. Log only command results and event counts, not RF payloads. */
/* Notifications may race RF_DEACTIVATE_RSP. Count the notification before
 * reading the matching reply. A different response is never acknowledged.
 * NCI RF_DISCOVER_NTF and RF_INTF_ACTIVATED_NTF have variable tails. */
static bool
p1_nq_notice(struct p1_nci_state *e,bool *selected,const uint8_t *p,unsigned n)
{
    if (n<3 || n!=3u+p[2] || p[0]!=0x61) goto unknown;
    if (p[1]==3 && p[2]>=5 && p[2]==5u+p[6]) ++e->discovery;
    else if (p[1]==5 && p[2]>=11 && p[2]>=11u+p[9] &&
             p[2]==11u+p[9]+p[13+p[9]]) {
        ++e->activation;*selected=true;
    } else if (p[1]==6 && p[2]==2 && !p[3]) {
        ++e->deactivation;*selected=false;
    } else goto unknown;
    return true;
unknown:
    ++e->other;
    return false;
}
static bool
p1_nq_receive(struct p1_nci *r,bool *selected,unsigned oid,uint32_t *status)
{
    uint8_t p[258]={0};
    for (unsigned i=0;i<=8;i++) {
        if (!p1_nci_packet(r,p)) return false;
        if (status && p[0]==0x41 && p[1]==oid && p[2]==1) {
            *status=p[3];return !p[3];
        }
        if (!p1_nq_notice(&r->state,selected,p,3u+p[2])) return false;
        if (!status) return true;
        ++r->state.interleaved;
    }
    return false;
}
static void
p1_nq_poll(struct p1_nci *s)
{
    static const uint8_t map[]={0x21,0,13,4, 1,1,1, 2,1,1, 3,1,1, 4,1,2};
    static const uint8_t poll[]={0x21,3,7,3, 0,1, 1,1, 2,1};
    static const uint8_t idle[]={0x21,6,1,0};
    struct p1_nci r=*s;
    struct p1_nci_state *e=&r.state;
    e->map=e->poll=e->stop=256;
    bool requested=false,safe=true,selected=false;
    const vm_offset_t irq=r.hw.pin[P1_NFC_IRQ].base+4;
    if (s->version!=0x20 || s->maker!=4 || s->ctrl_max<13 || !s->frame_if || !s->iso_if) goto out;
    if (!p1_nci_transfer(&r,map,NULL,sizeof(map)) || !p1_nq_receive(&r,&selected,0,&e->map)) goto out;
    requested=true;
    if (!p1_nci_transfer(&r,poll,NULL,sizeof(poll)) || !p1_nq_receive(&r,&selected,3,&e->poll)) goto stop;
    if (!e->interleaved)
        for (;e->ms<500 && !(rd(irq)&1);e->ms++) spin_us(1000);
stop:
    /* A late activation can have raised IRQ immediately before shutdown. */
    for (unsigned i=0;i<8 && (rd(irq)&1);i++) {
        if (!p1_nq_receive(&r,&selected,0,NULL)) break;
    }
    if (p1_nci_transfer(&r,idle,NULL,sizeof(idle)) && p1_nq_receive(&r,&selected,6,&e->stop)) {
        for (unsigned i=0;i<100;i++) {
            if ((rd(irq)&1) && !p1_nq_receive(&r,&selected,0,NULL)) break;
            if (e->deactivation && !selected && !(rd(irq)&1)) break;
            spin_us(1000);
        }
    }
    safe=!e->stop && !selected && !e->other && p1_nci_pads(&r.hw,true);
    if (!safe) {
        e->reset=1;
        /* A failed stop must not leave the field running. FIRM is still
         * held low. Return VEN to its captured state after a normal reset. */
        const struct p1_nfc_pin *v=&r.hw.pin[P1_NFC_VEN],*f=&r.hw.pin[P1_NFC_FIRM];
        if (p1_nq_low(f) && rd(v->base)==v->cfg && rd(v->base+8)==v->irq) {
            spin_us(10000);wr(v->base+4,0);spin_us(10000);
            bool off=!rd(v->base+4);
            spin_us(10000);
            if (p1_nq_low(f)) {wr(v->base+4,v->io&2);spin_us(10000);}
            safe=off && p1_nci_pads(&r.hw,true);
        }
    }
out:
    s->restored=s->restored && safe && r.restored;
    e->tx=r.sent-s->sent;e->rx=r.received-s->received;e->io=r.io_error;e->safe=safe;
    s->state=*e;
    say("P1nstate: abi=%u interleaved=%u reset=%u selected=%u\n",
        P1_NCI_STATE_VERSION,e->interleaved,e->reset,(unsigned)selected);
    say("P1nrf: map=%u requested=%u poll=%u stop=%u ms=%u discovery=%u activation=%u deactivation=%u other=%u tx=%u rx=%u io=%u safe=%u\n",
        e->map,(unsigned)requested,e->poll,e->stop,e->ms,e->discovery,e->activation,e->deactivation,
        e->other,e->tx,e->rx,e->io,e->safe);
}
