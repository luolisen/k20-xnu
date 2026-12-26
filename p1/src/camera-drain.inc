/* 20F66 RAM-only graph stop observer. No ownership, blocking, queued
 * work or new graph callbacks. Read the same formats that BWGraph inspects
 * on its own timeout path. Never fetch names, settings or sample data. */
static IMP p1_orig_graph_stop,p1_orig_audio_stop,p1_orig_eod,p1_orig_mov_eod;
static IMP p1_orig_in_format,p1_orig_out_format,p1_orig_active;
static unsigned long long p1_bw_us(void) {
    mach_timebase_info_data_t tb={0};
    if (mach_timebase_info(&tb)!=KERN_SUCCESS || !tb.denom)return 0;
    return (unsigned long long)((__uint128_t)mach_absolute_time()*tb.numer/tb.denom/1000);
}
#ifdef P1_CAMERA_WRITER
#include "camera-writer.inc"
#endif
static const char *p1_bw_name(id endpoint) {
    id node=((id(*)(id,SEL))objc_msgSend)(endpoint,sel_registerName("node"));
    return node?object_getClassName(node):"-";
}
static BOOL p1_bw_stop(id self,SEL sel,id *err,IMP orig) {
    unsigned long long start=p1_bw_us();
    say("P1drain: begin node=%s us=%llu\n",object_getClassName(self),start);
    BOOL ok=((BOOL(*)(id,SEL,id *))orig)(self,sel,err);
    say("P1drain: end node=%s ok=%d elapsed=%llu\n",object_getClassName(self),!!ok,p1_bw_us()-start);
    return ok;
}
static BOOL p1_bw_graph_stop(id self,SEL sel,id *err) {
    BOOL result=p1_bw_stop(self,sel,err,p1_orig_graph_stop);
#ifdef P1_CAMERA_WRITER
    p1_video_totals();
#endif
    return result;
}
static BOOL p1_bw_audio_stop(id self,SEL sel,id *err) {
    return p1_bw_stop(self,sel,err,p1_orig_audio_stop);
}
static void p1_bw_eod(id self,SEL sel) {
    say("P1drain: output node=%s us=%llu\n",p1_bw_name(self),p1_bw_us());
    ((void(*)(id,SEL))p1_orig_eod)(self,sel);
}
static void p1_bw_movies(id self,SEL sel,id input) {
    say("P1drain: movie begin us=%llu\n",p1_bw_us());
    ((void(*)(id,SEL,id))p1_orig_mov_eod)(self,sel,input);
    say("P1drain: movie end us=%llu\n",p1_bw_us());
}
static id __attribute__((noinline)) p1_bw_in(id self,SEL sel) {
    uintptr_t pc=(uintptr_t)__builtin_return_address(0)-slide;
    id result=((id(*)(id,SEL))p1_orig_in_format)(self,sel);
    if (pc==0x1a213a45cUL || pc==0x1a213a6a0UL || pc==0x1a213ac28UL)
        say("P1drain: timeout input=%s live=%d site=%u\n",p1_bw_name(self),result!=nil,
            pc==0x1a213a45cUL?1:pc==0x1a213a6a0UL?4:5);
    return result;
}
static id __attribute__((noinline)) p1_bw_out(id self,SEL sel) {
    uintptr_t pc=(uintptr_t)__builtin_return_address(0)-slide;
    id result=((id(*)(id,SEL))p1_orig_out_format)(self,sel);
    if (pc==0x1a213a474UL || pc==0x1a213a65cUL)
        say("P1drain: timeout output=%s live=%d site=%u\n",p1_bw_name(self),result!=nil,
            pc==0x1a213a474UL?2:3);
    return result;
}
static BOOL __attribute__((noinline)) p1_bw_active(id self,SEL sel) {
    uintptr_t pc=(uintptr_t)__builtin_return_address(0)-slide;
    BOOL value=((BOOL(*)(id,SEL))p1_orig_active)(self,sel);
#ifdef P1_CAMERA_WRITER
    if (pc==0x1a213ab94UL && value)p1_writer_report();
#endif
    if (pc==0x1a213ab94UL)say("P1drain: timeout sink=%s active=%d\n",object_getClassName(self),!!value);
    return value;
}
