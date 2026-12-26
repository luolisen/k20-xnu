/* Host exercise of the exact transition functions used by the iOS bridge. */
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <sched.h>
#include <string.h>
#define OUTPUTS 3
#define ERR_NOT_AVAILABLE (-12783)
typedef int OSStatus;
struct output { _Atomic uint64_t delivered; };
struct camera { unsigned sensor; };
struct stream {
    const struct camera *camera;
    pthread_mutex_t lock;
    pthread_t worker;
    _Atomic bool running,graph_running;
    bool worker_started;
    uint64_t worker_serial;
    _Atomic uint64_t frames;
    int format_index;
    struct output out[OUTPUTS];
};
typedef struct stream *CMBaseObjectRef;
static CMBaseObjectRef all_streams[2];
static struct stream *stream_of(void *p) { return p; }
static void output_state(const char *label,struct output *out) { (void)label;(void)out; }
static void let_go(struct output *out) { (void)out; }
static uint64_t mach_absolute_time(void) {return 1;}
static double camera_interval_ms(uint64_t a,uint64_t b) {return b-a;}
static _Atomic unsigned joined,idle,errors,early,refused,created,reaped,peak,active,opened;
static _Atomic int fail_create,fail_join,exit_early,recursive;
static void say(const char *format,...) {
    if(strstr(format,"worker-joined=1"))joined++;
    if(strstr(format,"stop idle:"))idle++;
    if(strstr(format," failed:"))errors++;
    if(strstr(format,"ended before stop"))early++;
    if(strstr(format,"reentry refused:"))refused++;
}
static int create_probe(pthread_t *thread,const pthread_attr_t *attr,void *(*proc)(void *),void *arg) {
    if(atomic_exchange(&fail_create,0)) return EAGAIN;
    int rc=pthread_create(thread,attr,proc,arg);
    if(!rc)created++;
    return rc;
}
static int join_probe(pthread_t thread,void **result) {
    if(atomic_exchange(&fail_join,0)) return EDEADLK;
    int rc=pthread_join(thread,result);
    if(!rc)reaped++;
    return rc;
}
static void *worker(void *);
#define pthread_create create_probe
#define pthread_join join_probe
#include "camera-lifetime.inc"
#undef pthread_create
#undef pthread_join
static void *worker(void *arg) {
    struct stream *s=arg;
    unsigned now=++active;
    assert(now==1);peak=now;
    if(atomic_exchange(&recursive,0)){
        assert(stream_start(s)==ERR_NOT_AVAILABLE);
        assert(stream_stop(s)==ERR_NOT_AVAILABLE);
    }
    opened++;
    if(!atomic_exchange(&exit_early,0)){
        while(s->running) {
            pthread_mutex_lock(&s->lock);
            if(s->graph_running){s->frames++;s->out[0].delivered++;}
            pthread_mutex_unlock(&s->lock);
            sched_yield();
        }
    }
    active--;return NULL;
}
static void *mix(void *arg) {
    uintptr_t id=(uintptr_t)arg;
    for(unsigned i=0;i<120;i++) {
        struct stream *s=all_streams[(id+i/3)%2];
        switch((i+id)%3) {
            case 0:assert(stream_start(s)==0);break;
            case 1:assert(stream_begin(s,false)==0);break;
            default:assert(stream_stop(s)==0);break;
        }
    }
    return NULL;
}
int main(void) {
    struct stream s[2]={0};
    for(int i=0;i<2;i++){assert(!pthread_mutex_init(&s[i].lock,NULL));all_streams[i]=&s[i];}
#ifdef P1_FRONT_PREVIEW
    const struct camera cameras[2]={{1},{2}};
    s[0].camera=cameras;s[1].camera=cameras+1;
    assert(!stream_begin(s+1,false) && !created && !s[1].worker_started);
#endif
    assert(!stream_stop(s) && idle==1 && !joined);
    fail_create=1;assert(stream_start(s)==ERR_NOT_AVAILABLE && !s->running && !s->graph_running && !s->worker_started);
    recursive=1;assert(!stream_begin(s,false) && !s->graph_running);
    while(!opened)sched_yield();
    assert(refused==2 && !stream_start(s) && s->graph_running && created==1);
    fail_join=1;assert(stream_stop(s)==ERR_NOT_AVAILABLE && errors==2 && !joined && s->worker_started);
    assert(!stream_stop(s) && joined==1 && reaped==1 && !s->worker_started);
    assert(!stream_stop(s) && idle==2 && joined==1);
    exit_early=1;assert(!stream_begin(s,false));
    while(s->running || !early)sched_yield();
    assert(s->worker_started && !stream_start(s) && created==3 && reaped==2 && s->graph_running);
    assert(!stream_start(s+1) && !s->running && !s->worker_started && (s+1)->worker_started);
#ifdef P1_FRONT_PREVIEW
    assert(!stream_begin(s,false) && s[1].worker_started && !s->worker_started);
    assert(!stream_begin(s+1,false) && !stream_start(s+1) && created==4);
#endif
    assert(!stream_stop(s+1));
    pthread_t clients[8];
    for(uintptr_t i=0;i<8;i++)assert(!pthread_create(&clients[i],NULL,mix,(void*)i));
    for(int i=0;i<8;i++)assert(!pthread_join(clients[i],NULL));
    for(int i=0;i<2;i++){
        assert(!stream_stop(&s[i]) && !s[i].running && !s[i].worker_started && !s[i].graph_running);
        assert(!pthread_mutex_destroy(&s[i].lock));
    }
    assert(created==reaped && created==opened && created==joined+1 && !active && peak==1 && early==1 && errors==2);
    assert(created==p1_stream_serial);
    printf("transitions=960 created=%u reaped=%u reported=%u idle=%u peak=%u errors=%u early=%u refused=%u\n",
           created,reaped,joined,idle,peak,errors,early,refused);
    return 0;
}
