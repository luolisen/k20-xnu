/* Optional one-window NCI discovery test. Map only standard poll protocols
 * seen in the reference vayu_nfc.c step3. Use passive A/B/F from the OEM
 * 0x4f mask, one OEM 500 ms period. Never select, read, emulate or write
 * a tag. Log only command results and event counts, not RF payloads. */
static bool
p1_nq_response(struct p1_nci *r,unsigned oid,unsigned *status)
{
    uint8_t packet[258]={0};
    if (!p1_nci_recv(r,packet,0x41,oid) || packet[2]!=1) return false;
    *status=packet[3];
    return !packet[3];
}
static bool
p1_nq_event(struct p1_nci *r,unsigned *found,unsigned *active,unsigned *other,unsigned *deactivated)
{
    uint8_t p[258]={0};
    if (!p1_nci_packet(r,p)) return false;
    if (p[0]==0x61 && p[1]==3 && p[2]>=5 && p[2]==5u+p[6]) ++*found;
    else if (p[0]==0x61 && p[1]==5 && p[2]>=11 && p[2]>=11u+p[9] &&
             p[2]==11u+p[9]+p[13+p[9]]) ++*active;
    else if (p[0]==0x61 && p[1]==6 && p[2]==2 && !p[3]) ++*deactivated;
    else ++*other;
    return true;
}
static void
p1_nq_poll(struct p1_nci *s)
{
    static const uint8_t map[]={0x21,0,13,4, 1,1,1, 2,1,1, 3,1,1, 4,1,2};
    static const uint8_t poll[]={0x21,3,7,3, 0,1, 1,1, 2,1};
    static const uint8_t idle[]={0x21,6,1,0};
    struct p1_nci r=*s;
    unsigned a=256,b=256,c=256,found=0,active=0,other=0,deactivated=0,ticks=0;
    bool requested=false,safe=true;
    const vm_offset_t irq=r.hw.pin[P1_NFC_IRQ].base+4;
    if (s->version!=0x20 || s->maker!=4 || s->ctrl_max<13 || !s->frame_if || !s->iso_if) goto out;
    if (!p1_nci_transfer(&r,map,NULL,sizeof(map)) || !p1_nq_response(&r,0,&a)) goto out;
    requested=true;
    if (!p1_nci_transfer(&r,poll,NULL,sizeof(poll)) || !p1_nq_response(&r,3,&b)) goto stop;
    for (;ticks<500 && !(rd(irq)&1);ticks++) spin_us(1000);
stop:
    /* A late activation can have raised IRQ immediately before shutdown. */
    for (unsigned i=0;i<8 && (rd(irq)&1);i++) {
        if (!p1_nq_event(&r,&found,&active,&other,&deactivated)) break;
    }
    if (p1_nci_transfer(&r,idle,NULL,sizeof(idle)) && p1_nq_response(&r,6,&c)) {
        for (unsigned i=0;i<100 && !deactivated;i++) {
            if ((rd(irq)&1) && !p1_nq_event(&r,&found,&active,&other,&deactivated)) break;
            spin_us(1000);
        }
    }
    safe=c==0 && (!active || deactivated) && p1_nci_pads(&r.hw,true);
    if (!safe) {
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
    say("P1nrf: map=%u requested=%u poll=%u stop=%u ms=%u discovery=%u activation=%u deactivation=%u other=%u tx=%u rx=%u io=%u safe=%u\n",
        a,(unsigned)requested,b,c,ticks,found,active,deactivated,other,r.sent-s->sent,r.received-s->received,r.io_error,(unsigned)safe);
}
