/* Only in the temporary 20F66 Camera diagnostics. Observe the three actual
 * delivery calls upstream of the unfinished QuickTime inputs. Sample just
 * the occupied callbacks if Apple's own graph stop timeout has fired. Never
 * suspend, resume, signal, or write to a thread. No image or audio data. */
#include <mach/mach.h>
#include <stdatomic.h>
#include "camera-encoder.inc"
struct p1_render_slot {
    _Atomic uint64_t seq,started;
    _Atomic uintptr_t low,high;
    _Atomic mach_port_t thread;
    _Atomic unsigned node;
};
static struct p1_render_slot p1_render_slots[12];
static _Atomic uint64_t p1_render_seq;
static _Atomic unsigned p1_render_in[3],p1_render_out[3],p1_render_overflow;
static _Atomic bool p1_writer_reported;
static IMP p1_render_original[3];
static const char *const p1_render_names[]={"movie","audio","orientation"};
/* Sample timing and format only. Never request, copy, or retain payloads. */
static void p1_writer_timing(unsigned kind,unsigned n,CMSampleBufferRef sample,unsigned long long now) {
    if (!sample)return;
    CMFormatDescriptionRef format=CMSampleBufferGetFormatDescription(sample);
    FourCharCode media=format?CMFormatDescriptionGetMediaType(format):0;
    FourCharCode codec=format?CMFormatDescriptionGetMediaSubType(format):0;
    unsigned nth=kind?0:p1_video_kind(media);
    if (!kind && media==kCMMediaType_Video) {
        size_t size=CMSampleBufferGetTotalSampleSize(sample);
        if (size)atomic_fetch_add(&p1_mov_payload,1);
        if (nth<=4 || !(nth%30))
            say("P1codec: movie n=%u us=%llu codec=%08x bytes=%zu ready=%u\n",nth,now,
                (unsigned)codec,size,!!CMSampleBufferDataIsReady(sample));
    }
    if (n>32 && (n%512) && (kind!=1 || n>64) && (kind || nth>4))return;
    const AudioStreamBasicDescription *asbd=media==kCMMediaType_Audio?
        CMAudioFormatDescriptionGetStreamBasicDescription(format):NULL;
    CMTime pts=CMSampleBufferGetPresentationTimeStamp(sample),duration=CMSampleBufferGetDuration(sample);
    say("P1sample: node=%s n=%u us=%llu type=%08x codec=%08x count=%lld pts=%lld/%d/%u dur=%lld/%d/%u rate=%.0f ch=%u bpf=%u\n",
        p1_render_names[kind],n,now,(unsigned)media,(unsigned)codec,(long long)CMSampleBufferGetNumSamples(sample),
        (long long)pts.value,pts.timescale,(unsigned)pts.flags,(long long)duration.value,duration.timescale,
        (unsigned)duration.flags,asbd?asbd->mSampleRate:0.0,asbd?(unsigned)asbd->mChannelsPerFrame:0,
        asbd?(unsigned)asbd->mBytesPerFrame:0);
}
static void p1_writer_report(void) {
    if (atomic_exchange(&p1_writer_reported,true))return;
    unsigned long long now=p1_bw_us();
    size_t len=0;uintptr_t base=(uintptr_t)_dyld_get_shared_cache_range(&len);
    for(unsigned i=0;i<3;i++)
        say("P1writer: node=%s entered=%u returned=%u overflow=%u us=%llu\n",
            p1_render_names[i],atomic_load(p1_render_in+i),atomic_load(p1_render_out+i),
            atomic_load(&p1_render_overflow),now);
    if (base!=CACHE_BASE+slide || !len)return;
    for(unsigned i=0;i<sizeof(p1_render_slots)/sizeof(*p1_render_slots);i++) {
        struct p1_render_slot *s=&p1_render_slots[i];
        uint64_t seq=atomic_load(&s->seq);
        if(!seq || seq==UINT64_MAX)continue;
        mach_port_t thread=atomic_load(&s->thread);
        uintptr_t lo=atomic_load(&s->low),hi=atomic_load(&s->high);
        unsigned node=atomic_load(&s->node);
        uint64_t start=atomic_load(&s->started);
        if(seq!=atomic_load(&s->seq) || node>=3 || !start || start>=now)continue;
        arm_thread_state64_t st={0};
        mach_msg_type_number_t count=ARM_THREAD_STATE64_COUNT;
        kern_return_t rc=thread_get_state(thread,ARM_THREAD_STATE64,(thread_state_t)&st,&count);
        uintptr_t pcs[26]={0};unsigned n=0;
        if (rc==KERN_SUCCESS && count==ARM_THREAD_STATE64_COUNT && hi>lo && hi-lo>=16) {
            pcs[n++]=arm_thread_state64_get_pc(st);pcs[n++]=arm_thread_state64_get_lr(st);
            uintptr_t fp=arm_thread_state64_get_fp(st);
            while(n<26 && fp>=lo && fp<=hi-16 && !(fp&15) && seq==atomic_load(&s->seq)) {
                uintptr_t pair[2]={0};
                vm_size_t got=0;
                if(vm_read_overwrite(mach_task_self(),fp,sizeof(pair),(vm_address_t)pair,&got)!=KERN_SUCCESS ||
                    got!=sizeof(pair) || !pair[1])break;
                pcs[n++]=pair[1];
                if(pair[0]<=fp)break;
                fp=pair[0];
            }
        }
        if(seq!=atomic_load(&s->seq))continue;
        say("P1writer: busy=%s id=%llu elapsed=%llu rc=%d frames=%u\n",
            p1_render_names[node],(unsigned long long)seq,now-start,rc,n);
        for(unsigned j=0;j<n;j++) {
            uintptr_t a=pcs[j];
            if(a>=base && a-base<len && !(a&3))
                say("P1writer: id=%llu frame=%u code=%lx\n",(unsigned long long)seq,j,(unsigned long)(a-slide));
        }
    }
}
static void p1_render_track(unsigned kind,id obj,SEL sel,CMSampleBufferRef sample,id input) {
    struct p1_render_slot *slot=NULL;
    unsigned n=atomic_fetch_add(&p1_render_in[kind],1)+1;
    uint64_t seq=atomic_fetch_add(&p1_render_seq,1)+1;
    uint64_t start=p1_bw_us();
    p1_writer_timing(kind,n,sample,start);
    for(unsigned i=0;i<sizeof(p1_render_slots)/sizeof(*p1_render_slots);i++) {
        uint64_t free=0;
        if(!atomic_compare_exchange_strong(&p1_render_slots[i].seq,&free,UINT64_MAX))continue;
        slot=&p1_render_slots[i];
        pthread_t self=pthread_self();
        uintptr_t hi=(uintptr_t)pthread_get_stackaddr_np(self);
        size_t size=pthread_get_stacksize_np(self);
        atomic_store(&slot->low,size<=hi?hi-size:hi);
        atomic_store(&slot->high,hi);
        atomic_store(&slot->started,start);
        atomic_store(&slot->node,kind);
        atomic_store(&slot->thread,pthread_mach_thread_np(self));
        atomic_store(&slot->seq,seq);
        break;
    }
    if(!slot)atomic_fetch_add(&p1_render_overflow,1);
    if(n==1 || !(n%125))say("P1writer: enter=%s n=%u us=%llu\n",p1_render_names[kind],n,(unsigned long long)start);
    ((void(*)(id,SEL,CMSampleBufferRef,id))p1_render_original[kind])(obj,sel,sample,input);
    if(slot)atomic_store(&slot->seq,0);
    atomic_fetch_add(&p1_render_out[kind],1);
    unsigned long long dt=p1_bw_us()-start;
    if(dt>=100000)say("P1writer: slow=%s n=%u elapsed=%llu\n",p1_render_names[kind],n,dt);
}
#define P1_TRACK_RENDER(name,i) static void name(id obj,SEL sel,CMSampleBufferRef sample,id input) { \
    p1_render_track(i,obj,sel,sample,input); }
P1_TRACK_RENDER(p1_movie_render,0)
P1_TRACK_RENDER(p1_audio_render,1)
P1_TRACK_RENDER(p1_orientation_render,2)
#undef P1_TRACK_RENDER
