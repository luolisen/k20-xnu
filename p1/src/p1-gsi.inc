/* Raphael EE0 boot diagnostic. Only the command pair, before MPSS.
 * MiCode 663db50e drivers/platform/msm/gsi/{gsi.c,gsi.h,gsi_reg_v1.h}
 * and include/linux/msm_gsi.h. No IPA endpoint, data session or RF changes.
 * A GPI NOP raises a completion without referencing a payload buffer. */
#define P1_GSI_PARAM2 0x1f040u
#define P1_GSI_NOP (4u << 16)
_Static_assert(sizeof(struct event)==ELEMENT_SIZE && sizeof(struct tre)==ELEMENT_SIZE,
    "GSI descriptor layout");

static bool
p1_gsi_unused(void)
{
    uint32_t param=gsi_rd(P1_GSI_PARAM2);
    unsigned nc=(param&0xf8)>>3,ne=(param&0x1f00)>>8;
    if(nc<7 || nc>31 || ne<4 || ne>24 || !(gsi_rd(GSI_STATUS)&1) || (gsi_rd(CNTXT_GLOB_IRQ_STTS)&1)){
        hakios_tl("p1gsi: invalid capabilities channels=%u events=%u error=%#x\n",nc,ne,gsi_rd(ERROR_LOG));
        return false;
    }
    unsigned busy=0;
    for(unsigned i=0;i<nc;i++)busy+=((gsi_rd(CH_CNTXT(i,0))>>20)&15)!=0;
    for(unsigned i=0;i<ne;i++)busy+=((gsi_rd(EV_CNTXT(i,0))>>20)&15)!=0;
    hakios_tl("p1gsi: EE0 channels=%u events=%u busy=%u\n",nc,ne,busy);
    if(busy)return false;
    /* gsi_register_device(), lines 1253-55. On this unit ERROR_LOG can
     * contain power-on residue before registration. A latched ERROR_INT
     * is never cleared here, nor is any in-use execution environment. */
    uint32_t before=gsi_rd(ERROR_LOG);
    if(gsi_rd(CNTXT_GLOB_IRQ_STTS)&1)return false;
    gsi_wr(ERROR_LOG,0);
    uint32_t after=gsi_rd(ERROR_LOG),irq=gsi_rd(CNTXT_GLOB_IRQ_STTS);
    hakios_tl("p1gsi: init log=%#x readback=%#x error_irq=%u\n",before,after,irq&1);
    return !after && !(irq&1);
}

static bool
p1_gsi_release(struct channel *ch)
{
    uint32_t c=channel_state(ch),e=event_ring_state(ch);
    if(c==CH_STATE_STARTED || c==4u){
        if(!gsi_command(ch,false,GSI_CH_STOP,CH_STATE_STOPPED))return false;
        c=channel_state(ch);
    }
    ch->started=false;
    if(c==CH_STATE_STOPPED){
        if(!gsi_command(ch,false,GSI_CH_RESET,CH_STATE_ALLOCATED))return false;
        c=channel_state(ch);
    }
    if(c==CH_STATE_ALLOCATED && !gsi_command(ch,false,GSI_CH_DE_ALLOC,CH_STATE_NOT_ALLOCATED))return false;
    if(channel_state(ch)!=CH_STATE_NOT_ALLOCATED)return false;
    if(e==EV_STATE_ALLOCATED && !gsi_command(ch,true,GSI_EVT_DE_ALLOC,EV_STATE_NOT_ALLOCATED))return false;
    return event_ring_state(ch)==EV_STATE_NOT_ALLOCATED;
}

/* Validate the entire address before narrowing any field to a slot number.
 * Ignore stale entries and never infer completion from a moving pointer alone. */
static bool
p1_gsi_match(const struct channel *ch,const struct event *e,uint64_t expected)
{
    if(ch->id!=e->chid || (e->code!=1 && e->code!=2) || e->xfer!=expected)return false;
    return expected>=ch->tre_ring.phys && expected-ch->tre_ring.phys<(uint64_t)ch->slots*ELEMENT_SIZE &&
        !((expected-ch->tre_ring.phys)%ELEMENT_SIZE);
}

static void
p1_gsi_nop_done(struct channel *ch,const struct event *entry,void *context)
{
    struct command_done *pending=context;
    hakios_tl("p1gsi: event chid=%u type=%u code=%u ptr_match=%u len=%u\n",
        entry->chid,entry->type,entry->code,entry->xfer==pending->tre,entry->len);
    pending->code=entry->code;
    if(!pending->done && p1_gsi_match(ch,entry,pending->tre)){
        pending->done=true;
        ch->done++;
    }else ch->errors++;
}

/* Run once while this boot owns both streams and the EE is unused.
 * Do not free any DMA memory until the device is reset. */
bool
p1_gsi_probe(void)
{
    static bool attempted;
    const uint32_t masks[]={CNTXT_INTSET,CNTXT_SRC_CH_IRQ_MSK,CNTXT_SRC_EV_CH_IRQ_MSK,
        CNTXT_GLOB_IRQ_EN,CNTXT_SRC_IEOB_IRQ_MSK,CNTXT_GSI_IRQ_EN,CNTXT_TYPE_IRQ_MSK};
    uint32_t saved[sizeof(masks)/sizeof(*masks)];
    struct channel *ch=&command;
    hakios_tl("p1gsi: attempt=%u prepared=%u ready=%u page=%u previous=%u\n",
        attempted,prepared,ready,(unsigned)PAGE_SIZE,!!gsi_regs || !!ipa_regs);
    if(attempted || prepared || ready || PAGE_SIZE!=RECEIVE_BUFFER || gsi_regs || ipa_regs)return false;
    attempted=true;
    gsi_regs=ml_io_map(GSI_PHYS_DEFAULT+GSI_FROM,GSI_SIZE);
    if(!gsi_regs){hakios_tl("p1gsi: map failed\n");return false;}
    if(!channel_memory(ch)){hakios_tl("p1gsi: allocation failed\n");return false;}
    if(!p1_gsi_unused())return false;
    for(unsigned i=0;i<sizeof(masks)/sizeof(*masks);i++)saved[i]=gsi_rd(masks[i]);
    gsi_interrupts_off();
    bool good=false;
    struct command_done pending={.tre=ch->tre_ring.phys};
    unsigned step=1;
    if(!channel_setup(ch))goto out;
    step=2;
    if(!gsi_command(ch,false,GSI_CH_START,CH_STATE_STARTED))goto out;
    hakios_tl("p1gsi: ring base matches event=%d command=%d read_pointer=%d\n",
        gsi_rd(EV_CNTXT(ch->ring_id,2))==(uint32_t)ch->event_ring.phys && gsi_rd(EV_CNTXT(ch->ring_id,3))==(uint32_t)(ch->event_ring.phys>>32),
        gsi_rd(CH_CNTXT(ch->id,2))==(uint32_t)ch->tre_ring.phys && gsi_rd(CH_CNTXT(ch->id,3))==(uint32_t)(ch->tre_ring.phys>>32),
        gsi_rd(EV_CNTXT(ch->ring_id,4))==(uint32_t)ch->event_ring.phys);
    ch->started=true;
    gsi_wr(CH_DOORBELL(ch->id)+4,(uint32_t)(ch->tre_ring.phys>>32));
    step=3;
    tre_fill(ch,ch->next,0,0,P1_GSI_NOP|TRE_IEOT);
    ch->next++;
    channel_doorbell(ch);
    for(unsigned i=0;i<1000 && !pending.done && !ch->errors;i++){
        channel_events(ch,p1_gsi_nop_done,&pending);
        if(!pending.done)delay_for_interval(100,NSEC_PER_USEC);
    }
    good=pending.done && ch->done==1 && ch->events==1 && !ch->errors && !gsi_rd(ERROR_LOG) && !(gsi_rd(CNTXT_GLOB_IRQ_STTS)&1);
out:
    hakios_tl("p1gsi: NOP step=%u completion=%u code=%u errors=%llu ch=%u ev=%u hw=%#x\n",
        step,good,pending.code,ch->errors,channel_state(ch),event_ring_state(ch),gsi_rd(ERROR_LOG));
    bool released=p1_gsi_release(ch),restored=false;
    if(released){
        restored=true;
        for(unsigned i=0;i<sizeof(masks)/sizeof(*masks);i++){
            gsi_wr(masks[i],saved[i]);
            if(gsi_rd(masks[i])!=saved[i])restored=false;
        }
    }
    hakios_tl("p1gsi: release=%u masks=%u ch=%u ev=%u\n",
        released,restored,channel_state(ch),event_ring_state(ch));
    return good && released && restored;
}
