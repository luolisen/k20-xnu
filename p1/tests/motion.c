/* Reuse isolated QRTR fixtures, replace the sender with a complete simulated
 * peer. No external DSP, filesystem or UI calls. */
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <assert.h>
#include <stdarg.h>
#include "p1-motion-convert.h"
#define P1_MOTION_SIM 1
#define LCK_MTX_DECLARE(n,g) int n
#define QRTR_CONTROL 0xfffffffeu
#define QRTR_US 1u
static bool p1_motion_enabled=true,p1_slpi_cancel,p1_fusion_enabled,p1_compass_enabled;
static uint64_t mach_absolute_time(void){static uint64_t stamp;return ++stamp;}
static void lck_mtx_lock(int *m){assert(!*m);*m=1;}
static void lck_mtx_unlock(int *m){assert(*m);*m=0;}
static void tell(const char *fmt,...){(void)fmt;}
enum {QRTR_DATA=1,QRTR_HELLO=2,QRTR_BYE=3,QRTR_NEW_SERVER=4,QRTR_DEL_SERVER=5,QRTR_DEL_CLIENT=6};
struct qrtr_header {uint32_t version,type,from_node,from_port,confirm,size,to_node,to_port;};
struct qrtr_control {uint32_t command,words[4];};
static int qrtr_out_packet(uint32_t,uint32_t,uint32_t,uint32_t,const void *,uint32_t);
#if defined(P1_TEST_CONTINUOUS)
static bool p1_continuous=true;
static void sleep_ms(unsigned);
#endif
#include "p1-ssc-client.inc"
#include "motion-vectors.inc"
static unsigned order,closed;
static int qrtr_out_packet(uint32_t type,uint32_t from,uint32_t node,uint32_t port,const void *data,uint32_t n) {
    assert(!p1_ssc_lock && node==9);
    if (type==QRTR_DEL_CLIENT) {
        const struct qrtr_control *q=data;
        assert(port==QRTR_CONTROL && from==0x4000+closed && q->words[0]==1 && q->words[1]==from);
        closed++;return 0;
    }
    assert(type==QRTR_DATA && port==12 && order<sizeof(expect)/sizeof(*expect) && from==0x4000u+expect[order].slot);
    assert(n==expect[order].size && !memcmp(data,expect[order].data,n));
    order++;return 0;
}
static void input(unsigned slot,const uint8_t *v,unsigned n)
{
    struct qrtr_header header={.type=1,.from_node=9,.from_port=12,.to_node=1,.to_port=0x4000+slot,.size=n};
    assert(p1_ssc_receive(&header,v));
}
#if defined(P1_TEST_CONTINUOUS)
static unsigned attempts;
static void sleep_ms(unsigned ms) {
    assert(ms==10 && !p1_ssc_lock);
    attempts++;
    if (attempts!=2) return;
    assert(order==32);
    for (unsigned i=22;i<order;i++) {
        const struct fixture *f=expect+i;
#if defined(P1_TEST_MISSING_STOP)
        if (i==29) continue;
#endif
        input(f->slot,f->reply,f->nreply);
    }
}
#endif
#define SEND(i,b) input(i,b,sizeof(b))
int main(void)
{
#if P1_TEST_FUSION
    p1_fusion_enabled=true;
#if P1_TEST_COMPASS
    p1_compass_enabled=true;
#endif
#endif
    p1_ssc.enabled=true;
    struct qrtr_control hello={.command=QRTR_HELLO};
    struct qrtr_control serve={.command=QRTR_NEW_SERVER,.words={400,1,9,12}};
    struct qrtr_header record={.from_node=9,.size=sizeof(hello)};
    p1_ssc_event(&record,&hello);p1_ssc_event(&record,&serve);
    assert(p1_ssc.peer==9 && p1_ssc.port==12);
    for (unsigned tick=0;tick<(p1_compass_enabled?P1_COMPASS_TICKS:P1_MOTION_TICKS);tick++) {
        unsigned last=order;
        p1_ssc_tick(tick);
        for (;last<order;last++) {
            const struct fixture *f=expect+last;
            input(f->slot,f->reply,f->nreply);
            if (f->suid) input(f->slot,f->suid,f->nsuid);
        }
        if (tick!=110) continue;
        assert(!p1_motion.written[0]);
        SEND(7,unreliable);SEND(7,nostatus);SEND(7,malformed);SEND(7,incomplete);
        assert(!p1_motion.written[0] && p1_ssc.clients[7].bad==2);
        SEND(7,accel);SEND(8,gyro);SEND(9,mag);SEND(12,light);SEND(13,prox);
        for (unsigned i=0;i<5;i++) assert(p1_motion.written[i]==1 && p1_motion.values[i][0].quality==3);
        assert(p1_motion.values[4][0].bits[0]==1 && p1_motion.values[4][0].bits[1]==734);
        assert(p1_motion_float(p1_motion.values[3][0].bits[0])==127.5);
        SEND(14,gcal);SEND(15,mcal);SEND(15,badcal);SEND(15,badmatrix);SEND(15,badtime);SEND(15,badstatus);
        assert(p1_ssc.clients[15].bad==4);
        assert(p1_motion.correction[0].flags==1 && p1_motion.correction[1].flags==7 && p1_motion.correction[1].revision==1);
        bool corrected=true;double xyz[3]={0};
        assert(p1_motion_vector(&p1_motion.values[0][0],0,NULL,xyz,&corrected) && !corrected);
        assert(fabs(xyz[2]+1.0)<0.00001);
        assert(p1_motion_vector(&p1_motion.values[1][0],1,p1_motion.correction,xyz,&corrected) && corrected);
        assert(xyz[0]==0.5 && xyz[1]==1 && xyz[2]==-1);
        struct p1_motion_cal c=p1_motion.correction[1];
        assert(p1_motion_vector(&p1_motion.values[2][0],2,&c,xyz,&corrected) && corrected);
        assert(xyz[0]==5 && xyz[1]==-3 && xyz[2]==9);
        c.hub=99999;
        assert(p1_motion_vector(&p1_motion.values[2][0],2,&c,xyz,&corrected) && !corrected && xyz[2]==4);
        c.hub=1;c.quality=0;
        assert(p1_motion_vector(&p1_motion.values[2][0],2,&c,xyz,&corrected) && !corrected && xyz[0]==2);
        c.quality=3;c.matrix[1]=0x7fc00000;
        assert(!p1_motion_vector(&p1_motion.values[2][0],2,&c,xyz,&corrected));
        unsigned dropped=0;
        assert(p1_motion_begin(64,27,&dropped)==32 && dropped==5);
        assert(p1_motion_begin(2,0xfffffffdu,&dropped)==0xfffffffdu && dropped==5);
        assert(p1_motion.online && p1_motion.version==P1_MOTION_VERSION);
        uint8_t work[96]={0};
        for(unsigned s=7;s<=8;s++) {
            assert(!p1_ssc_encode(work,sizeof(work),1,s,P1_SSC_ASK,(struct p1_uid){3,4}));
            assert(!p1_ssc_encode(work,sizeof(work),1,s,P1_SSC_ENABLE,(struct p1_uid){3,4}));
        }
#if P1_TEST_FUSION
        SEND(19,geo);SEND(20,game);SEND(21,orient);
        SEND(19,invalid_norm);SEND(19,invalid_lane);SEND(19,short_quat);
        assert(p1_ssc.clients[19].bad==3 && p1_ssc.clients[19].seen.samples==1);
        SEND(19,unknown_quat);SEND(19,geo);
        assert(p1_ssc.clients[19].faults[2]==1 && p1_ssc.clients[19].faults[3]==3);
        assert(p1_motion.rotated[0]==1 && p1_motion.rotated[1]==1);
        assert(p1_motion_float(p1_motion.rotation[0][0].xyzw[3])==1.0);
        assert(p1_motion_float(p1_motion.rotation[1][0].xyzw[2])==-.5);
        SEND(21,bad_orient);SEND(21,none_orient);
        assert(p1_ssc.clients[21].bad==1 && p1_ssc.clients[21].seen.last[0]==-1);
        SEND(12,als_extended);SEND(12,als_short);SEND(12,als_many);SEND(12,als_negative);
        SEND(12,als_cfg);SEND(12,als_cfg_dupe);
        const struct p1_ssc_observation *o=&p1_ssc.clients[12].seen;
        assert(o->width_min==1 && o->width_max==6 && o->rate==10000 && o->present==3 && !o->dri);
        assert(p1_motion.written[3]==3 && o->configs==1 && p1_ssc.clients[12].bad==3);
        assert(p1_ssc.clients[7].seen.initial_unreliable==1);
        assert(p1_ssc.clients[7].seen.valid_min[2]==9807 && p1_ssc.clients[7].seen.min[2]==-34000);
        SEND(14,newer);
        assert(!p1_motion_at(&p1_motion,1,24) && p1_motion_at(&p1_motion,1,25)->revision==1);
        assert(p1_motion_at(&p1_motion,1,50)->revision==1 && p1_motion_at(&p1_motion,1,51)->revision==2);
        SEND(14,barrier);
        assert(!p1_motion_at(&p1_motion,1,52)->quality && !p1_motion_at(&p1_motion,1,80)->flags);
        assert(p1_motion_at(&p1_motion,1,51)->quality==3);
        SEND(14,same_time);SEND(14,late_cal);
        assert(p1_motion_at(&p1_motion,1,52)->revision==4 && p1_ssc.clients[14].bad==1);
        assert(!p1_motion_at(&p1_motion,0,60) && !p1_motion_at(&p1_motion,3,60));
        for (unsigned rev=5;rev<=45;rev++) {
            struct p1_motion_cal fresh={.hub=rev+100,.revision=rev,.quality=2,.flags=1};
            p1_motion.correction[0]=p1_motion.history[0][(rev-1)%P1_MOTION_DEPTH]=fresh;
        }
        assert(p1_motion_at(&p1_motion,1,114)->revision==14 && !p1_motion_at(&p1_motion,1,113));
        p1_motion.history[0][(35-1)%P1_MOTION_DEPTH].revision=3;
        assert(!p1_motion_at(&p1_motion,1,130) && p1_motion_at(&p1_motion,1,140)->revision==40);
#endif
    }
#if defined(P1_TEST_CONTINUOUS)
    for (unsigned tick=P1_COMPASS_TICKS;tick<100000;tick++) p1_ssc_tick(tick);
    assert(!closed && order==22 && p1_motion.online);
    unsigned active=0,ack=0;
#if defined(P1_TEST_MISSING_STOP)
    assert(!p1_ssc_drain(&active,&ack));
    assert(active==10 && ack==9 && attempts==50 && closed==22);
    puts("expired reply recorded, 22 clients closed");return 0;
#else
    assert(p1_ssc_drain(&active,&ack));
    assert(active==10 && ack==10 && attempts==2 && closed==22);
#endif
#endif
    assert(order==sizeof(expect)/sizeof(*expect) && closed==(p1_fusion_enabled?22u:16u));
    for (unsigned i=0;i<closed;i++) {
        struct p1_ssc_port *p=p1_ssc.clients+i;
        assert(p->reply && p->closed && (p1_is_lookup(i) || p->stop_reply));
    }
    p1_ssc_summary();assert(!p1_motion.online);
    printf("%u ports, %u exact requests, 5 sensors, 2 calibrations, quality, conversion, lifetime passed\n",closed,order);
    return 0;
}
