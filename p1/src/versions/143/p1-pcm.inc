/* Temporary handset recording on the existing Raphael ADSP and 0x1b21
 * translation. No Redwood microphone clock, pin, port or codec is touched.
 * Mode 9 emits aggregate statistics only. Mode 10 is tied to a reader. */
enum { P1_AFE=4, P1_ASM=7, P1_ADM=8, P1_TX_PORT=0x4001, P1_ASM_STREAM=0x201,
       P1_PCM_SLOTS=8, P1_PCM_STRIDE=4096, P1_PCM_FRAMES=960, P1_PCM_BYTES=P1_PCM_FRAMES*4,
       P1_PCM_TOKEN=0x40000000, P1_PCM_TARGET=150 };
struct p1_pcm_path {
    uintptr_t base;
    uint64_t dsp;
    uint32_t token_base,handle,copp,stage,sent,consumed,frames,used,nonzero[2],peak[2],different;
    uint64_t energy[2],start,duration,first_us;
    unsigned early_periods,early_peak,early_nonzero,early_changes;
    uint64_t hpf_due_us,hpf_done_us;
    uint32_t state[P1_PCM_SLOTS],token[P1_PCM_SLOTS],size[P1_PCM_SLOTS],offset[P1_PCM_SLOTS];
    uint32_t active,fault,events,layout,rollback,last_op,last_status;
    uint32_t varying[2],bad_port,bad_opcode,bad_length,bad_addr,bad_shape,bad_status;
    bool usable,handler;
    bool allocated,port,mapped,stream,device,running,expired;
};
static struct p1_pcm_path p1_pcm;
static uint32_t p1_pcm_session,p1_pcm_serial;
static bool p1_pcm_wanted(void)
{
    return !p1_pcm_session || hakios_raphael_input_requested(p1_pcm_session);
}

/* Event storage is static. Only the APR receive thread changes pending to
 * complete. The drain only reads a slot after acquiring its completion. */
static bool
p1_pcm_event(uint8_t service,uint16_t port,uint32_t op,uint32_t token,const uint32_t *p,uint32_t bytes)
{
    struct p1_pcm_path *c=&p1_pcm;
    if (service!=P1_ASM || (token&0xc0000000u)!=P1_PCM_TOKEN) return false;
    if (!__atomic_load_n(&c->active,__ATOMIC_ACQUIRE)) return true;
    if (token<c->token_base || __atomic_load_n(&c->fault,__ATOMIC_ACQUIRE)) return true;
    unsigned i=token&7u;
    uint32_t err=0,layout=0;
    uint64_t addr=c->dsp+i*P1_PCM_STRIDE;
    if (__atomic_load_n(&c->state[i],__ATOMIC_ACQUIRE)!=1 || c->token[i]!=token) err=1;
    else if (port!=P1_ASM_STREAM || op!=0x10d9a || bytes<24 || !p || p[0]) err=2;
    else if (p[1]!=(uint32_t)addr || p[2]!=(uint32_t)(addr>>32)) err=3;
    else if (p[3]==c->handle && p[4]==P1_PCM_BYTES) layout=1;
    else if (p[4]==c->handle && p[3]==P1_PCM_BYTES) layout=2;
    else err=4;
    if (!err && (p[5] || (c->layout && c->layout!=layout))) err=5;
    if (err) {
        /* Metadata only. Never dereference an address supplied in a reply. */
        c->bad_port=port;c->bad_opcode=op;c->bad_length=bytes;
        if (p && bytes>=4) c->bad_status=p[0];
        if (p && bytes>=24) {
            c->bad_addr=(p[1]==(uint32_t)addr) | ((p[2]==(uint32_t)(addr>>32))<<1);
            c->bad_shape=(p[3]==c->handle) | ((p[4]==c->handle)<<1) |
                ((p[3]==P1_PCM_BYTES)<<2) | ((p[4]==P1_PCM_BYTES)<<3) | ((!p[5])<<4);
        }
        __atomic_store_n(&c->fault,err,__ATOMIC_RELEASE);
        return true;
    }
    c->layout=layout;
    c->size[i]=P1_PCM_BYTES;c->offset[i]=0;
    __atomic_fetch_add(&c->events,1,__ATOMIC_RELAXED);
    __atomic_store_n(&c->state[i],2,__ATOMIC_RELEASE);
    return true;
}

static bool
p1_pcm_command(unsigned service,unsigned port,unsigned op,const void *payload,unsigned length,
    unsigned expected,uint32_t *data)
{
    struct p1_pcm_path *c=&p1_pcm;
    struct hakios_apr_answer ans={0};
    bool answered=hakios_adsp_apr(service,port,0,op,payload,length,1000,&ans);
    bool valid=answered && ans.opcode==(expected?expected:0x110e8u);
    if (!answered || (ans.opcode!=0x110e8u && !valid)) c->expired=true;
    if (!expected) valid=valid && ans.length>=8 && ans.words[0]==op && ans.words[1]==0;
    else if (expected==0x10d93) {
        valid=valid && ans.length>=4 && ans.words[0] && data;
        if (valid) *data=ans.words[0];
    } else {
        valid=valid && expected==0x10329 && ans.length>=8 && !ans.words[0] &&
            (ans.words[1]&65535)!=65535 && data;
        if (valid) *data=ans.words[1]&65535;
    }
    if (!valid) {
        if (answered && (ans.opcode!=0x110e8u || ans.length<8 || ans.words[0]!=op || !ans.words[1]))
            c->expired=true;
        c->last_op=op;c->last_status=ans.length>=8 && ans.opcode==0x110e8u?ans.words[1]:~0u;
        tell("P1pcm: reject stage=%u service=%u command=%u answered=%u opcode=%u size=%u status=%u\n",
            c->stage,service,op,(unsigned)answered,ans.opcode,ans.length,c->last_status);
    }
    return valid;
}

static bool
p1_pcm_afe_start(void)
{
    struct p1_pcm_path *c=&p1_pcm;
    if (c->used || c->allocated || c->port || c->active || !hakios_is_raphael()) return false;
    *c=(struct p1_pcm_path){.used=1,.stage=1,.token_base=P1_PCM_TOKEN|(p1_pcm_session?p1_pcm_serial:0)};
    struct {
        uint16_t port,bytes;
        uint32_t addr_lo,addr_hi,handle,module,param;
        uint16_t size,pad;
        uint32_t version;
        uint16_t device,bits,format,channels;
        uint8_t shared[8];
        uint32_t rate;
    } __attribute__((packed)) config={P1_TX_PORT,36,0,0,0,0x1020c,0x10212,24,0,1,0,16,0,2,{135,136},48000};
    _Static_assert(sizeof(config)==52,"AFE port command");
    uint16_t start[]={P1_TX_PORT,0};
    if (!p1_pcm_command(P1_AFE,0,0x100ef,&config,sizeof(config),0,NULL)) return false;
    c->stage=2;
    c->port=p1_pcm_command(P1_AFE,0,0x100e5,start,sizeof(start),0,NULL);
    return c->port;
}

static bool
p1_pcm_open(void)
{
    struct p1_pcm_path *c=&p1_pcm;
    uint32_t bytes=0;
    if (!c->port || c->allocated) return false;
    c->stage=3;
    if (!hakios_audio_dsp_memory(&c->base,&c->dsp,&bytes)) return false;
    c->allocated=true;
    if (bytes<P1_PCM_SLOTS*P1_PCM_STRIDE || !c->base || !c->dsp || ((c->base|c->dsp)&4095)) return false;
    c->usable=true;
    memset((void *)c->base,0,P1_PCM_SLOTS*P1_PCM_STRIDE);
    p1_pcm_sync(c->base,P1_PCM_SLOTS*P1_PCM_STRIDE,true);
    uint32_t map[]={3u|(1u<<16),0,(uint32_t)c->dsp,(uint32_t)(c->dsp>>32),P1_PCM_SLOTS*P1_PCM_STRIDE};
    uint32_t read[]={0,0,0x10c68,0x10da5,16};
    uint32_t encoder[]={0x10da3,28,0,20,2u|(16u<<16),48000,1,0x0201,0};
    uint32_t open[]={2u<<16,P1_TX_PORT|0xffff0000u,0x10312,2u|(16u<<16),48000,0x0201,0};
    uint32_t route[]={1,1,2u|(1u<<16),0},run[]={0,0,0};
    c->stage=4;
    if (!p1_pcm_command(P1_ASM,0,0x10d92,map,sizeof(map),0x10d93,&c->handle)) return false;
    c->mapped=true;c->stage=5;
    if (!p1_pcm_command(P1_ASM,P1_ASM_STREAM,0x10db4,read,sizeof(read),0,NULL)) return false;
    c->stream=true;c->stage=6;
    if (!p1_pcm_command(P1_ASM,P1_ASM_STREAM,0x10c10,encoder,sizeof(encoder),0,NULL)) return false;
    c->stage=7;
    if (!p1_pcm_command(P1_ADM,P1_TX_PORT,0x10326,open,sizeof(open),0x10329,&c->copp)) return false;
    c->device=true;c->stage=8;route[3]=c->copp;
    if (!p1_pcm_command(P1_ADM,0,0x10325,route,sizeof(route),0,NULL)) return false;
    c->stage=9;
    hakios_adsp_apr_events_second(p1_pcm_event);c->handler=true;
    if (!p1_pcm_command(P1_ASM,P1_ASM_STREAM,0x10daa,run,sizeof(run),0,NULL)) return false;
    c->running=true;
    __atomic_store_n(&c->active,1,__ATOMIC_RELEASE);
    return true;
}

static bool
p1_pcm_submit(unsigned i)
{
    struct p1_pcm_path *c=&p1_pcm;
    if (i>=P1_PCM_SLOTS || !c->running || (!p1_pcm_session && c->sent>=P1_PCM_TARGET) ||
        c->sent>=0x80000000u-c->token_base-8 || (c->sent&7)!=i ||
        __atomic_load_n(&c->state[i],__ATOMIC_ACQUIRE)) return false;
    uint64_t addr=c->dsp+i*P1_PCM_STRIDE;
    uint32_t request[]={(uint32_t)addr,(uint32_t)(addr>>32),c->handle,P1_PCM_BYTES,i};
    c->token[i]=c->token_base+c->sent;
    __atomic_store_n(&c->state[i],1,__ATOMIC_RELEASE);
    if (!hakios_adsp_apr(P1_ASM,P1_ASM_STREAM,c->token[i],0x10dac,request,sizeof(request),0,NULL)) {
        __atomic_store_n(&c->state[i],0,__ATOMIC_RELEASE);
        return false;
    }
    ++c->sent;
    return true;
}

static void
p1_pcm_measure(struct p1_pcm_path *c,unsigned i)
{
    uintptr_t addr=c->base+i*P1_PCM_STRIDE;
    p1_pcm_sync(addr,P1_PCM_STRIDE,false);
    const int16_t *data=(const int16_t *)(addr+c->offset[i]);
    unsigned frames=c->size[i]/4;
    unsigned change[2]={0};
    for (unsigned k=0;k<frames;++k) {
        c->different+=data[2*k]!=data[2*k+1];
        for (unsigned ch=0;ch<2;++ch) {
            int x=data[2*k+ch];
            change[ch]|=x!=data[ch];
            unsigned mag=(unsigned)(x<0?-x:x);
            if (mag>c->peak[ch]) c->peak[ch]=mag;
            c->nonzero[ch]+=mag!=0;
            c->energy[ch]+=(uint64_t)mag*mag;
        }
    }
    for (unsigned ch=0;ch<2;++ch) c->varying[ch]+=change[ch];
    if (p1_pcm_session) hakios_raphael_input_feed(p1_pcm_session,data,frames);
    c->frames+=frames;
}

static bool
p1_pcm_capture(uint64_t due,bool (*finish)(void *),void *owner)
{
    struct p1_pcm_path *c=&p1_pcm;
    if (!!due!=!!finish || !!finish!=!!owner || (due && !p1_pcm_session) ||
        !p1_pcm_wanted() || !p1_pcm_open()) return false;
    if (p1_pcm_session && !p1_pcm_wanted()) return true;
    c->stage=10;c->start=now_us();
    for (unsigned i=0;i<P1_PCM_SLOTS;++i) if (!p1_pcm_submit(i)) return false;
    uint64_t last=c->start;
    c->stage=11;
    while (p1_pcm_session || c->consumed<P1_PCM_TARGET) {
        if (!p1_pcm_wanted()) break;
        unsigned i=c->consumed&7u;
        uint64_t now=now_us();
        c->duration=now-c->start;
        /* Keep all codec work on the capture worker. The callback runs
         * once, never on APR RX, and cannot outlive its enclosing request. */
        if (finish && now>=due) {
            c->early_periods=c->consumed;c->early_peak=c->peak[0];
            c->early_nonzero=c->nonzero[0];c->early_changes=c->varying[0];
            c->hpf_due_us=due;
            if (!finish(owner)) return false;
            c->hpf_done_us=now_us();
            finish=NULL;
            continue;
        }
        if (__atomic_load_n(&c->fault,__ATOMIC_ACQUIRE) || now-last>=1000000 || (!p1_pcm_session && c->duration>=5000000))
            return false;
        if (__atomic_load_n(&c->state[i],__ATOMIC_ACQUIRE)!=2) {sleep_ms(1);continue;}
        if (c->size[i]!=P1_PCM_BYTES || c->offset[i]) return false;
        if (!c->consumed) c->first_us=now;
        p1_pcm_measure(c,i);
        __atomic_store_n(&c->state[i],0,__ATOMIC_RELEASE);
        last=now;++c->consumed;
        if ((p1_pcm_session && c->consumed==1) ||
            (!(c->consumed%50) && (!p1_pcm_session || c->consumed<=150 || !(c->consumed%1500)))) tell("P1pcm: progress periods=%u frames=%u peak=%u/%u nonzero=%u/%u diff=%u vary=%u/%u us=%llu\n",
            c->consumed,c->frames,c->peak[0],c->peak[1],c->nonzero[0],c->nonzero[1],c->different,c->varying[0],c->varying[1],
            (unsigned long long)c->duration);
        if ((p1_pcm_session || c->sent<P1_PCM_TARGET) && !p1_pcm_submit(i)) return false;
    }
    c->stage=12;
    return true;
}

static void
p1_pcm_release(struct p1_pcm_path *c)
{
    if (!c->allocated) return;
    if (c->usable) {
        memset((void *)c->base,0,P1_PCM_SLOTS*P1_PCM_STRIDE);
        p1_pcm_sync(c->base,P1_PCM_SLOTS*P1_PCM_STRIDE,true);
    }
    hakios_audio_dsp_memory_put();
    c->allocated=c->usable=false;
}

static void
p1_pcm_after_shutdown(void)
{
    if (p1_pcm.allocated) {
        p1_pcm_release(&p1_pcm);
        tell("P1pcm: reserved buffer released after DSP shutdown\n");
    }
}

static bool
p1_pcm_end(void)
{
    struct p1_pcm_path *c=&p1_pcm;
    if (!c->used) return false;
    if (p1_pcm_session) {
        /* The DSP may flush up to eight submitted reads with zero bytes on
         * close. Retire these tokens before asking the stream to stop. */
        __atomic_store_n(&c->active,0,__ATOMIC_RELEASE);
        p1_pcm_serial=((c->token_base-P1_PCM_TOKEN+c->sent+7u)&~7u);
    }
    uint16_t stop[]={P1_TX_PORT,0};
    if (c->stream) {
        if (p1_pcm_command(P1_ASM,P1_ASM_STREAM,0x10bcd,NULL,0,0,NULL)) c->stream=c->running=false;
        else c->rollback|=1;
    }
    __atomic_store_n(&c->active,0,__ATOMIC_RELEASE);
    if (c->handler) {hakios_adsp_apr_events_second(NULL);c->handler=false;}
    if (c->device) {
        if (p1_pcm_command(P1_ADM,c->copp,0x10327,NULL,0,0,NULL)) c->device=false;
        else c->rollback|=2;
    }
    if (c->port) {
        if (p1_pcm_command(P1_AFE,0,0x100e6,stop,sizeof(stop),0,NULL)) c->port=false;
        else c->rollback|=4;
    }
    if (c->mapped && !c->stream && !c->expired) {
        if (p1_pcm_command(P1_ASM,0,0x10d94,&c->handle,sizeof(c->handle),0,NULL)) c->mapped=false;
        else c->rollback|=8;
    }
    /* On uncertain DMA ownership the translation and pages remain reserved
     * until the audio DSP is stopped. No recycled page can become a target. */
    if (c->allocated && !c->mapped && !c->stream && !c->expired) p1_pcm_release(c);
    uint32_t fault=__atomic_load_n(&c->fault,__ATOMIC_ACQUIRE);
    if (fault) tell("P1pcm: event code=%u port=%u op=%u length=%u address=%u shape=%u status=%u\n",
        fault,c->bad_port,c->bad_opcode,c->bad_length,c->bad_addr,c->bad_shape,c->bad_status);
    if (c->allocated || c->expired) c->rollback|=16;
    tell("P1pcm: end stage=%u sent=%u events=%u consumed=%u frames=%u layout=%u fault=%u rollback=%u reserved=%u energy=%llu/%llu\n",
        c->stage,c->sent,__atomic_load_n(&c->events,__ATOMIC_ACQUIRE),c->consumed,c->frames,
        c->layout,fault,c->rollback,(unsigned)c->allocated,
        (unsigned long long)c->energy[0],(unsigned long long)c->energy[1]);
    return !c->rollback;
}
