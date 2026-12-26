/* One consumer (the audio server) and one producer (the capture worker).
 * All mutations happen under the device mutex. The consumer copies into a
 * bounded kernel scratch area and drops the mutex before copying to userland. */
#ifndef P1_MIC_RING_H
#define P1_MIC_RING_H
enum { P1_MIC_RING=16384,P1_MIC_KEEP=1920,P1_MIC_MOST=4800 };
struct p1_mic_queue {
    int16_t samples[P1_MIC_RING];
    uint64_t produced,consumed,dropped,short_reads,empty;
    uint32_t epoch,reader;
    bool primed;
};
static void
p1_mic_clear(struct p1_mic_queue *q)
{
    memset(q,0,sizeof(*q));
}
static bool
p1_mic_push(struct p1_mic_queue *q,uint32_t epoch,const int16_t *stereo,unsigned count)
{
    if (!q->reader || !epoch || q->epoch!=epoch || !stereo || !count || count>960) return false;
    /* Raphael main-mic uses ADC3. Handset channel 135 exposes the same ADC
     * on the left. Preserve its polarity and level, no automatic gain. */
    for (unsigned i=0;i<count;++i) q->samples[(q->produced+i)%P1_MIC_RING]=stereo[2*i];
    q->produced+=count;
    return true;
}
static unsigned
p1_mic_pop(struct p1_mic_queue *q,uint32_t reader,uint32_t epoch,int16_t *p,unsigned want)
{
    if (!reader || q->reader!=reader || !epoch || q->epoch!=epoch || !p || !want) return 0;
    uint64_t at=q->consumed+q->dropped;
    uint64_t have=q->produced-at;
    if (have>P1_MIC_MOST) {
        q->dropped+=have-P1_MIC_KEEP;
        at=q->produced-P1_MIC_KEEP;
        have=P1_MIC_KEEP;
    }
    if (!q->primed && have<P1_MIC_KEEP) {++q->empty;return 0;}
    q->primed=true;
    if (have<want) {++q->short_reads;q->primed=false;want=(unsigned)have;}
    for (unsigned i=0;i<want;++i) p[i]=q->samples[(at+i)%P1_MIC_RING];
    q->consumed+=want;
    return want;
}
#endif
