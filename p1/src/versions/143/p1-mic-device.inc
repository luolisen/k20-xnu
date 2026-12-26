/* The registered audio server plug-in opens this input for actual recording.
 * Only runtime sample delivery. No file, direct register or debug read API.
 * This path never invokes the Redwood SoundWire setup. */
#include "p1-mic-ring.h"
static LCK_MTX_DECLARE(p1_mic_mutex,&mic_lock_group);
static struct p1_mic_queue p1_mic_queue;
static uint32_t p1_mic_requested,p1_mic_seq,p1_mic_down;
static void
p1_input_log(const char *fmt,...)
{
    char line[256];
    va_list args;va_start(args,fmt);vsnprintf(line,sizeof(line),fmt,args);va_end(args);
    for (const char *p=line;*p;++p) loader_log_putc(*p);
    printf("%s",line);
}
extern bool hakios_raphael_input_session(uint32_t);
bool hakios_raphael_input_requested(uint32_t);
void hakios_raphael_input_feed(uint32_t,const int16_t *,unsigned);

bool
hakios_raphael_input_requested(uint32_t epoch)
{
    return epoch && !__atomic_load_n(&p1_mic_down,__ATOMIC_ACQUIRE) &&
        __atomic_load_n(&p1_mic_requested,__ATOMIC_ACQUIRE)==epoch;
}

void
hakios_raphael_input_feed(uint32_t epoch,const int16_t *data,unsigned frames)
{
    lck_mtx_lock(&p1_mic_mutex);
    if (hakios_raphael_input_requested(epoch)) (void)p1_mic_push(&p1_mic_queue,epoch,data,frames);
    lck_mtx_unlock(&p1_mic_mutex);
}

static int
p1_mic_dev_open(__unused dev_t dev,int flags,__unused int type,struct proc *p)
{
    char name[32]={0};
    proc_selfname(name,sizeof(name));
    if (strcmp(name,"mediaserverd") || !(flags&FREAD) || (flags&FWRITE)) return EACCES;
    uint32_t reader=(uint32_t)proc_pid(p);
    if (!reader) return EACCES;
    lck_mtx_lock(&p1_mic_mutex);
    if (p1_mic_queue.reader || __atomic_load_n(&p1_mic_down,__ATOMIC_ACQUIRE) || p1_mic_seq==~0u) {
        lck_mtx_unlock(&p1_mic_mutex);return EBUSY;
    }
    p1_mic_clear(&p1_mic_queue);
    p1_mic_queue.reader=reader;
    uint32_t epoch=p1_mic_queue.epoch=++p1_mic_seq;
    __atomic_store_n(&p1_mic_requested,epoch,__ATOMIC_RELEASE);
    lck_mtx_unlock(&p1_mic_mutex);
    p1_input_log("P1input: open session=%u\n",epoch);
    return 0;
}

static int
p1_mic_dev_close(__unused dev_t dev,__unused int flags,__unused int type,__unused struct proc *p)
{
    lck_mtx_lock(&p1_mic_mutex);
    __atomic_store_n(&p1_mic_requested,0,__ATOMIC_RELEASE);
    struct p1_mic_queue *q=&p1_mic_queue;
    uint32_t epoch=q->epoch;
    uint64_t filled=q->produced,taken=q->consumed,drop=q->dropped,shorts=q->short_reads,empty=q->empty;
    p1_mic_clear(q);
    lck_mtx_unlock(&p1_mic_mutex);
    p1_input_log("P1input: close session=%u filled=%llu taken=%llu late=%llu short=%llu empty=%llu\n",
        epoch,(unsigned long long)filled,(unsigned long long)taken,(unsigned long long)drop,
        (unsigned long long)shorts,(unsigned long long)empty);
    return 0;
}

static int
p1_mic_dev_read(__unused dev_t dev,struct uio *uio,__unused int ioflag)
{
    uint32_t reader=(uint32_t)proc_selfpid();
    uint32_t epoch=__atomic_load_n(&p1_mic_requested,__ATOMIC_ACQUIRE);
    if (!hakios_raphael_input_requested(epoch)) return 0;
    int16_t copy[512];
    int err=0;
    while (!err && uio_resid(uio)>=2) {
        unsigned want=uio_resid(uio)>=1024?512:(unsigned)uio_resid(uio)/2;
        lck_mtx_lock(&p1_mic_mutex);
        unsigned got=p1_mic_pop(&p1_mic_queue,reader,epoch,copy,want);
        lck_mtx_unlock(&p1_mic_mutex);
        if (got) err=uiomove((caddr_t)copy,(int)got*2,uio);
        if (got<want) break;
    }
    memset(copy,0,sizeof(copy));
    return err;
}

static const struct cdevsw p1_mic_ops={
    .d_open=p1_mic_dev_open,.d_close=p1_mic_dev_close,.d_read=p1_mic_dev_read,.d_write=eno_rdwrt,
    .d_ioctl=eno_ioctl,.d_stop=eno_stop,.d_reset=eno_reset,.d_select=eno_select,
    .d_mmap=eno_mmap,.d_strategy=eno_strat,.d_type=0
};

static void
p1_mic_worker(__unused void *arg,__unused wait_result_t result)
{
    int major=cdevsw_add(-1,&p1_mic_ops);
    bool ready=major>=0 && devfs_make_node(makedev(major,0),DEVFS_CHAR,UID_ROOT,GID_WHEEL,0444,"hakios-mic")!=NULL;
    p1_input_log("P1input: device=%u rate=48000 channels=1 adc=3\n",(unsigned)ready);
    uint32_t last=0;
    while (ready && !__atomic_load_n(&p1_mic_down,__ATOMIC_ACQUIRE)) {
        uint32_t epoch=__atomic_load_n(&p1_mic_requested,__ATOMIC_ACQUIRE);
        if (!epoch || epoch==last) {sleep_ms(10);continue;}
        last=epoch;
        lck_mtx_lock(&mic_lock);
        if (hakios_raphael_input_requested(epoch)) {
            bool safe=hakios_raphael_input_session(epoch);
            p1_input_log("P1input: returned session=%u reusable=%u\n",epoch,(unsigned)safe);
            if (!safe) __atomic_store_n(&p1_mic_down,1,__ATOMIC_RELEASE);
        }
        lck_mtx_unlock(&mic_lock);
    }
    thread_terminate(current_thread());
}

static void
p1_mic_start(void)
{
    thread_t t;
    if (kernel_thread_start(p1_mic_worker,NULL,&t)!=KERN_SUCCESS) {
        p1_input_log("P1input: worker unavailable\n");return;
    }
    thread_deallocate(t);
}

static void
p1_mic_stop(void)
{
    __atomic_store_n(&p1_mic_down,1,__ATOMIC_RELEASE);
    /* The worker holds mic_lock through all bus, codec, stream and DMA
     * cleanup. This lock is always taken before dsp_lock in the caller. */
    lck_mtx_lock(&mic_lock);
    lck_mtx_unlock(&mic_lock);
    lck_mtx_lock(&p1_mic_mutex);
    __atomic_store_n(&p1_mic_requested,0,__ATOMIC_RELEASE);
    p1_mic_clear(&p1_mic_queue);
    lck_mtx_unlock(&p1_mic_mutex);
}
