/* A stream's graph lock belongs to the output path. Keep lifetime changes
 * on a separate gate, and never hold the graph lock during pthread_join.
 * No transition may join itself or re-enter while a callback is in flight. */
static pthread_mutex_t p1_stream_gate=PTHREAD_MUTEX_INITIALIZER;
static uint64_t p1_stream_serial;
static _Thread_local bool p1_in_worker, p1_in_transition;

static void *
p1_stream_worker(void *context)
{
    struct stream *s=stream_of(context);
    p1_in_worker=true;
    void *status=worker(context);
    /* Early open, selection or read failure must not leave an apparently
     * active thread forever. The next Begin/Stop still owns the join. */
    if (s->running) {
        s->running=false;
        say("Raphael stream worker ended before stop");
    }
    p1_in_worker=false;
    return status;
}

static OSStatus
p1_stream_reap(struct stream *s)
{
    int err=pthread_join(s->worker,NULL);
    if (err) {
        say("Raphael stream join failed: error=%d id=%llu",err,(unsigned long long)s->worker_serial);
        return ERR_NOT_AVAILABLE;
    }
    s->worker_started=false;
    return 0;
}

static OSStatus
p1_stream_stop_locked(CMBaseObjectRef o)
{
    struct stream *s=stream_of(o);
    uint64_t began=mach_absolute_time();
    if (s->worker_started)
        say("stream: stop (%llu frames, %llu pictures given)",(unsigned long long)s->frames,
            (unsigned long long)s->out[0].delivered);
    pthread_mutex_lock(&s->lock);
    s->graph_running=false;
    s->running=false;
    for (int i=0;i<OUTPUTS;i++) let_go(&s->out[i]);
    pthread_mutex_unlock(&s->lock);
    if (!s->worker_started) {
        say("Raphael stream stop idle: worker-started=0 id=%llu",(unsigned long long)s->worker_serial);
        return 0;
    }
    OSStatus rc=p1_stream_reap(s);
    if (!rc) say("Raphael stream stop complete: %.2f ms, worker-joined=1 id=%llu",
                 camera_interval_ms(began,mach_absolute_time()),(unsigned long long)s->worker_serial);
    return rc;
}

static OSStatus
p1_stream_begin_locked(CMBaseObjectRef o,bool graph)
{
    struct stream *s=stream_of(o);
#ifdef P1_FRONT_PREVIEW
    /* A reservation may be followed by relinquish with no graph start.
     * Never raise the module, or evict a live front stream, for enumeration. */
    if (!graph && (s->camera->sensor==2 || (all_streams[1] &&
            stream_of(all_streams[1])->worker_started))) {
        say("P1front: reserved sensor=%u deferred=1",s->camera->sensor);
        return 0;
    }
    if (graph) say("P1front: graph sensor=%u",s->camera->sensor);
#endif
    if (s->worker_started && !s->running) {
        OSStatus rc=p1_stream_reap(s);
        if (rc) return rc;
        pthread_mutex_lock(&s->lock);
        for (int i=0;i<OUTPUTS;i++) let_go(&s->out[i]);
        pthread_mutex_unlock(&s->lock);
        say("Raphael stream previous worker reaped id=%llu",(unsigned long long)s->worker_serial);
    }
    if (graph) {
        pthread_mutex_lock(&s->lock);
        s->graph_running=true;
        for (int i=0;i<OUTPUTS;i++) output_state("stream: graph start state",&s->out[i]);
        pthread_mutex_unlock(&s->lock);
        say("stream: the graph starts the stream (format %d)",s->format_index);
    }
    if (s->worker_started) return s->running ? 0 : ERR_NOT_AVAILABLE;
    for (int i=0;i<2;i++) {
        CMBaseObjectRef other=all_streams[i];
        if (other && other!=o && stream_of(other)->worker_started) {
            OSStatus rc=p1_stream_stop_locked(other);
            if (rc) { s->graph_running=false; return rc; }
        }
    }
    s->frames=0;
    for (int i=0;i<OUTPUTS;i++) s->out[i].delivered=0;
    s->running=true;
    say("stream: frames begin (format %d)",s->format_index);
    int err=pthread_create(&s->worker,NULL,p1_stream_worker,o);
    if (err) {
        s->running=s->graph_running=false;
        say("Raphael stream create failed: error=%d",err);
        return ERR_NOT_AVAILABLE;
    }
    s->worker_started=true;
    s->worker_serial=++p1_stream_serial;
    say("Raphael stream start accepted: id=%llu graph=%u",(unsigned long long)s->worker_serial,graph);
    return 0;
}

static OSStatus
p1_stream_transition(CMBaseObjectRef o,bool stop,bool graph)
{
    if (p1_in_worker || p1_in_transition) {
        say("Raphael stream reentry refused: stop=%u graph=%u",stop,graph);
        return ERR_NOT_AVAILABLE;
    }
    p1_in_transition=true;
    if (pthread_mutex_lock(&p1_stream_gate)) {
        p1_in_transition=false;
        return ERR_NOT_AVAILABLE;
    }
    OSStatus rc=stop ? p1_stream_stop_locked(o) : p1_stream_begin_locked(o,graph);
    pthread_mutex_unlock(&p1_stream_gate);
    p1_in_transition=false;
    return rc;
}
static OSStatus stream_begin(CMBaseObjectRef o,bool graph) { return p1_stream_transition(o,false,graph); }
static OSStatus stream_start(CMBaseObjectRef o) { return stream_begin(o,true); }
static OSStatus stream_stop(CMBaseObjectRef o) { return p1_stream_transition(o,true,false); }
