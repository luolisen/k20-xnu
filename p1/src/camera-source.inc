/* CPU IDs are instantaneous samples. A matching pair cannot rule out a
 * migration away and back. The source PTS is exactly the handler argument. */
static int p1_queue_cpu(void)
{
    size_t cpu=0;
    return !pthread_cpu_number_np(&cpu) && cpu<=INT32_MAX ? (int)cpu : -1;
}
static void p1_queue_source(const struct output *out,uint64_t seq,uint64_t end,CMTime pts)
{
    const struct callback_phase *p=&out->phase;
    bool valid=p->cpu0 && p->cpu0<=p->cpu1 && p->cpu1<=p->cpu2;
    say("P1src: n=%llu seq=%llu us=%.0f pts=%lld cpus=%d,%d,%d wall=%.0f cpu=%lld",
        (unsigned long long)out->rate_frames+1,(unsigned long long)seq,
        camera_interval_ms(0,end)*1000,p1_sink_pts(pts),p->core0,p->core1,p->core2,
        camera_interval_ms(p->taken,p->controlled)*1000,valid?(long long)(p->cpu2-p->cpu0):-1);
}
