/* RAM only. Drive the existing rwtouch input path, with a fresh main-queue
 * read of the desktop before each step. Never launch an app or save pixels. */
#define main p1_unused_rwtouch_main
#include "rwtouch.c"
#undef main
#define UI "kg.edu.alan.k20.library."
enum state { NONE, LOCKED, PAGE, LAST, OPEN, TODAY, COUNT };
static int tokens[COUNT];
static const char *const replies[COUNT]={NULL, UI "locked", UI "page", UI "last", UI "open", UI "today"};
static unsigned long long ticks_us(void) {
    return (unsigned long long)((__uint128_t)mach_absolute_time()*timebase.numer/timebase.denom/1000);
}
static enum state query(void) {
    int changed;
    for(int i=LOCKED;i<COUNT;i++)
        if(notify_check(tokens[i],&changed)!=NOTIFY_STATUS_OK)return NONE;
    if(notify_post(UI "query")!=NOTIFY_STATUS_OK)return NONE;
    for(unsigned tick=0;tick<20;tick++) {
        usleep(20000);
        for(int i=LOCKED;i<COUNT;i++) {
            if(notify_check(tokens[i],&changed)!=NOTIFY_STATUS_OK)return NONE;
            if(changed)return (enum state)i;
        }
    }
    return NONE;
}
static enum state stable(void) {
    enum state prev=NONE;
    for(int i=0;i<72;i++) {
        enum state s=query();
        if(s!=NONE && s==prev)return s;
        prev=s;
        usleep(350000);
    }
    return NONE;
}
static int number;
static enum state move(enum state from,const char *tag,double x,double y,double to_x,double to_y,int ms,int hold) {
    ++number;
    printf("p1ui: begin n=%d kind=%s from=%d us=%llu duration=%d hold=%d\n",
           number,tag,from,ticks_us(),ms,hold);
    drag(x,y,to_x,to_y,ms,hold,0);
    unsigned long long up=ticks_us();
    usleep(1900000);
    enum state to=stable();
    printf("p1ui: end n=%d to=%d up=%llu us=%llu\n",number,to,up,ticks_us());
    return to;
}
static int run(void) {
    /* Let the standard 20 s offscreen prewarm run first. The handshake
     * tolerates a slow SpringBoard start and both possible lock states. */
    sleep(43);
    if(stable()==NONE)return 0;
    /* Replies may queue while startup is in flight. Discard the first
     * group, let the home scene finish attaching, then query again. */
    sleep(5);
    enum state s=stable();
    if(s==LOCKED)s=move(s,"home",.50,.995,.50,.35,290,0);
    for(int i=0;s==PAGE && i<3;i++)s=move(s,"next",.88,.51,.13,.51,330,0);
    if(s!=LAST)return 0;
    for(int trial=0;trial<3;trial++) {
        s=move(s,"drag",.89,.51,.35,.51,700,1200);
        if(s==LAST)s=move(s,"swipe",.89,.51,.13,.51,320,0);
        if(s!=OPEN)return 0;
        s=move(s,"back",.12,.51,.88,.51,340,0);
        if(s!=LAST)return 0;
    }
    /* Cross-check the other edge. Do not proceed on any unknown page. */
    if(s!=LAST)return 0;
    s=move(s,"previous",.12,.51,.88,.51,340,0);
    if(s!=PAGE)return 0;
    s=move(s,"today",.12,.51,.88,.51,340,0);
    if(s!=TODAY)return 0;
    s=move(s,"close",.88,.51,.13,.51,330,0);
    if(s!=PAGE)return 0;
    s=move(s,"next",.88,.51,.13,.51,330,0);
    if(s!=LAST)return 0;
    s=move(s,"reopen",.89,.51,.35,.51,700,1200);
    if(s!=OPEN)return 0;
    s=move(s,"back",.12,.51,.88,.51,340,0);
    return s==LAST;
}
int main(void) {
    setvbuf(stdout,NULL,_IONBF,0);
    pthread_set_qos_class_self_np(QOS_CLASS_USER_INTERACTIVE,0);
    if(mach_timebase_info(&timebase)!=KERN_SUCCESS || !timebase.denom)return 2;
    for(int i=LOCKED;i<COUNT;i++)
        if(notify_register_check(replies[i],&tokens[i])!=NOTIFY_STATUS_OK)return 2;
    device=open(HAKIOS_TOUCH_DEVICE,O_RDWR);
    if(device<0)return 2;
    int ok=run();
    close(device);
    for(int i=LOCKED;i<COUNT;i++)notify_cancel(tokens[i]);
    printf("p1ui: done verified=%d moves=%d us=%llu\n",ok,number,ticks_us());
    return ok?0:1;
}
