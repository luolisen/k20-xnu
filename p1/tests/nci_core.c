/* Pin-level peer for the production Raphael open-drain transport.
 * Synthetic NCI 1.x and 2.x replies. This is a host unit test only. */
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <stdarg.h>
typedef uintptr_t vm_offset_t;
static unsigned cfg[5],gpio[5],starts,stops,pulse,step,transfers,fail_at,nack_at,wakes,drop,changed,delay;
static bool active,pass,v2,quiet,cycle;
static unsigned control,inject,discard;
static char summary[512],poll_log[512];
static void say(const char *fmt,...){
    if(strstr(fmt,"P1nrf: map=")){
        va_list ap;va_start(ap,fmt);vsnprintf(poll_log,sizeof(poll_log),fmt,ap);va_end(ap);
    }
    if(strstr(fmt,"P1nci: mode=")){
        va_list ap;va_start(ap,fmt);vsnprintf(summary,sizeof(summary),fmt,ap);va_end(ap);
        pass=strstr(summary,"restored=1 idle=1 core=1")!=NULL;
    }
}
static void spin_us(unsigned t){assert(t==5||t==100||t==1000||(cycle && t==10000));delay+=t;}
static bool hakios_is_raphael(void){return true;}
static bool PE_parse_boot_argn(const char *k,uint32_t *v,unsigned len){
    assert(len==4);
    if(!strcmp(k,"ufs_write")||!strcmp(k,"modem")||!strcmp(k,"adsp"))*v=0;
    else if(!strcmp(k,"ufs")||!strcmp(k,"ipa_preboot"))*v=2;
    else if(!strcmp(k,"p1_rmtfs"))*v=1;
    else return false;
    return true;
}
static vm_offset_t raphael_camera_map(unsigned pa,unsigned size){
    static unsigned a[]={0x03927000,0x03928000,0x0352f000,0x03530000,0x03967000};
    assert(size==4096);
    for(unsigned i=0;i<5;i++)if(a[i]==pa)return (i+1)*4096;
    assert(0);return 0;
}
static const uint8_t reset[]={0x50,0x20,0,1,0},one[]={0x50,0x20,1,0},two[]={0x50,0x20,1,2,0,0};
static const uint8_t rsp1[]={0x51,0x40,0,3},rv1[]={0x51,0,0x10,0},rsp2[]={0x51,0x40,0,1},rv2[]={0x51,0};
static const uint8_t ntf[]={0x51,0x60,0,9},nv[]={0x51,2,0,0x20,4,4,0x11,0x22,0x33,0x44};
static const uint8_t ih1[]={0x51,0x40,1,19},iv1[]={0x51,0,0,0,0,0,2,1,2,1,0,1,255,0,0,4,1,2,3,4};
static const uint8_t ih2[]={0x51,0x40,1,18},iv2[]={0x51,0,0,0,0,0,1,0,1,255,1,1,0,0,2,1,0,2,0};
struct transaction{const uint8_t *b;unsigned n;};
#define T(x) {x,sizeof(x)}
static const struct transaction a1[]={T(reset),T(rsp1),T(rv1),T(one),T(ih1),T(iv1)};
static const struct transaction a2[]={T(reset),T(rsp2),T(rv2),T(ntf),T(nv),T(two),T(ih2),T(iv2)};
static const struct transaction *t;
static unsigned total;
static const uint8_t map_t[]={0x50,0x21,0,13,4,1,1,1,2,1,1,3,1,1,4,1,2},map_h[]={0x51,0x41,0,1};
static const uint8_t poll_t[]={0x50,0x21,3,7,3,0,1,1,1,2,1},poll_h[]={0x51,0x41,3,1};
static const uint8_t stop_t[]={0x50,0x21,6,1,0},stop_h[]={0x51,0x41,6,1},bad_status[]={0x51,3};
static const uint8_t act_h[]={0x51,0x61,5,11},act_d[]={0x51,1,1,2,0,8,1,0,0,0,0,0};
static const uint8_t deact_h[]={0x51,0x61,6,2},deact_d[]={0x51,0,0};
static const struct transaction advance[]={T(map_t),T(map_h),T(rv2),T(poll_t),T(poll_h),T(rv2)};
static const struct transaction finish[]={T(stop_t),T(stop_h),T(rv2)};
static bool nack,stuck;
static void wr(vm_offset_t a,uint32_t v){
    unsigned i=(unsigned)a/4096-1;
    if(i>=2){
        assert(cycle && !active);
        ++control;
        if(i==3){
            assert(a%4096==0 && (v==1 || v==513) && !gpio[3]);
            if(control==1)assert(v==513);
            if(control!=discard)cfg[3]=v;
        }else{
            assert(i==4 && a%4096==4 && (v==0 || v==2) && cfg[3]==513);
            assert(((control==2||control==4) && delay>=10700 && v==0) || ((control==3||control==5) && delay>=30700 && v==2));
            if(control!=discard)gpio[4]=v?3:0;
        }
        return;
    }
    assert(i<2 && (a%4096==0||a%4096==4));
    if(a%4096){assert(v==0);return;} /* neither line can drive high */
    assert(v==1 || v==3 || v==515);
    if(!i && !(cfg[1]&512)){
        if(!(cfg[0]&512) && (v&512)){
            assert(!active && step<total);active=true;starts++;pulse=0;nack=false;
        }else if((cfg[0]&512) && !(v&512) && active){
            if(!stuck && !nack)assert(pulse==9*t[step].n);
            if(!stuck && !nack)step++;
            active=false;stops++;
        }
    }
    cfg[i]=v;
}
static uint32_t rd(vm_offset_t a){
    unsigned i=(unsigned)a/4096-1,r=a%4096;
    assert(i<5 && (r==0||r==4||r==8));
    if(r==0)return cfg[i]^((inject && control==inject && i==3)?1u:0u);
    if(r==8)return (changed==i+1)?227:226;
    if(i==2)return !quiet && step<total && t[step].b[0]==0x51;
    if(i>=3)return gpio[i];
    if(i==1){
        if(active && !(cfg[1]&512) && fail_at && transfers+1==fail_at)stuck=true;
        return !(cfg[1]&512) && !stuck;
    }
    unsigned out=!(cfg[0]&512);
    if(!active || stuck || (cfg[1]&512))return out;
    assert(step<total);
    unsigned k=pulse/9,b=pulse%9;assert(k<t[step].n);
    unsigned octet=t[step].b[k];
    bool read=k && t[step].b[0]==0x51;
    transfers++;pulse++;
    if(b==8){
        if(read){assert(out==(k+1==t[step].n));return out;}
        assert(out);
        if(wakes && !k && !step){--wakes;nack=true;return 1;}
        if(transfers==nack_at){nack=true;return 1;}
        return 0;
    }
    unsigned bit=(octet>>(7-b))&1;
    if(read){assert(out);return bit^(transfers==drop);}
    assert(bit==out);
    return out;
}
#include "hakios.raphael-i2c.h"
#include "p1-nfc.inc"
#include "p1-nci-state.h"
static struct p1_nci_state report;
static unsigned published;
static void p1_nci_publish(const struct p1_nci_state *s){report=*s;published++;}
#include "p1-nci.inc"
#include "p1-nq-power.inc"
#include "p1-nq-poll.inc"
static void setup(bool newer){
    v2=newer;t=v2?a2:a1;total=v2?8:6;
    starts=stops=pulse=step=transfers=fail_at=nack_at=wakes=drop=changed=delay=0;
    active=pass=quiet=nack=stuck=cycle=false;control=inject=discard=0;
    for(unsigned i=0;i<5;i++){cfg[i]=i==4?512:1;gpio[i]=i==4?3:0;}
    *summary=0;published=0;memset(&report,0,sizeof(report));
}
static void run(void){
    p1_nci_probe(cycle?3:2);
    assert(delay<250000);
    assert(cfg[0]==1 && cfg[1]==1 && cfg[2]==1 && (cfg[3]==1 || (discard==4 && cfg[3]==513)) && cfg[4]==512);
    if(!stuck)assert(starts==stops && !active);
}
int main(void){
    (void)raphael_i2c_transfer;(void)p1_nfc_probe;
    unsigned faults=0;
    for(unsigned v=0;v<2;v++){
        setup(v);run();assert(pass && step==total && starts==total);
        unsigned pulses=transfers;
        for(unsigned i=1;i<=pulses;i++){
            setup(v);fail_at=i;run();assert(!pass);faults++;
        }
        for(unsigned i=0;i<4;i++){
            setup(v);wakes=i;run();assert(pass==(i<3));assert(starts==(i==3?3:total+i));
        }
        setup(v);quiet=true;run();assert(!pass && starts==1 && delay>=100000);
        setup(v);nack_at=18;run();assert(!pass && starts==1); /* no retry after data NACK */
        setup(v);nack_at=54;run();assert(!pass && starts==2); /* no read retries */
        for(unsigned i=1;i<=5;i++){setup(v);changed=i;run();assert(!pass && !starts);}
        for(unsigned i=55;i<63;i++){setup(v);drop=i;run();assert(!pass);}
        setup(v);gpio[3]=1;run();assert(!pass && !starts);
        setup(v);gpio[4]=0;run();assert(!pass && !starts);
        setup(v);cycle=true;run();assert(pass && control==4 && gpio[4]==3 && step==total);
        for(unsigned i=1;i<=4;i++){
            setup(v);cycle=true;discard=i;run();assert(!pass && (i==4 || !starts));
        }
        for(unsigned i=1;i<=3;i++){
            setup(v);cycle=true;inject=i;run();assert(!pass && !starts);
        }
        setup(v);cycle=true;wakes=3;run();assert(!pass && control==4 && gpio[4]==3 && starts==3);
        for(unsigned i=1;i<=pulses;i++){
            setup(v);cycle=true;fail_at=i;run();assert(!pass && control==4 && gpio[4]==3);faults++;
        }
        setup(v);struct p1_nci s={.version=v?0x20:0x10};
        const struct transaction m=t[total-1];
        for(unsigned n=0;n<m.n-1;n++)assert(!p1_nci_info(&s,m.b+1,n));
        assert(p1_nci_info(&s,m.b+1,m.n-1) && s.ctrl_max==255 && s.interfaces==2);
    }
    for(unsigned mode=0;mode<10;mode++){
        setup(true);cycle=true;
        struct transaction work[24]={0};t=work;
        memcpy(work,a2,sizeof(a2));memcpy(work+total,advance,sizeof(advance));total+=6;
        if(mode==1 || mode==5 || mode==6){
            work[total++]=(struct transaction)T(act_h);
            work[total++]=(struct transaction)T(act_d);
        }
        if(mode==2){total-=3;work[total-1]=(struct transaction)T(bad_status);}
        else {
            if(mode==3)work[total-1]=(struct transaction)T(bad_status);
            work[total++]=finish[0];
            if(mode==7 || mode==8){
                work[total++]=(struct transaction)T(act_h);
                work[total++]=(struct transaction)T(act_d);
            }
            if(mode==6 || mode==8 || mode==9){
                work[total++]=(struct transaction)T(deact_h);
                work[total++]=(struct transaction)T(deact_d);
            }
            work[total++]=finish[1];work[total++]=finish[2];
            if(mode==4)work[total-1]=(struct transaction)T(bad_status);
            if(mode==1 || mode==7){work[total++]=(struct transaction)T(deact_h);work[total++]=(struct transaction)T(deact_d);}
        }
        *poll_log=0;p1_nci_probe(4);
        assert(pass && !active && step==total && starts==stops && strstr(poll_log,"safe=1") && cfg[3]==1 && gpio[4]==3);
        assert(published==1 && report.abi==1 && report.safe && report.core && report.idle && report.restored);
        assert(report.reset==(mode==4 || mode==5));
        if(mode>=6) {
            assert(report.interleaved==(mode==8?2u:1u) && report.deactivation==1 &&
                   report.activation==(mode!=9) && !report.other && !report.stop && control==4);
            assert(report.rx==3+report.activation+report.deactivation);
        }
        if(mode==0)assert(strstr(poll_log,"map=0 requested=1 poll=0 stop=0 ms=500") && control==4);
        if(mode==1)assert(strstr(poll_log,"activation=1 deactivation=1") && control==4);
        if(mode==2)assert(strstr(poll_log,"map=3 requested=0") && control==4);
        if(mode==3)assert(strstr(poll_log,"poll=3 stop=0") && control==4);
        if(mode==4)assert(strstr(poll_log,"stop=3") && control==6);
        if(mode==5)assert(strstr(poll_log,"activation=1 deactivation=0") && control==6);
    }
    /* Every possible encoded technology and activation length, with short,
     * exact and malformed packets. A short packet may never set selected. */
    for (unsigned n=0;n<=255;n++) for(unsigned a=0;a<=255;a++){
        uint8_t data[258]={0x61,5,(uint8_t)n};
        data[9]=(uint8_t)a;
        struct p1_nci_state e={0};bool selected=false;
        bool ok=p1_nq_notice(&e,&selected,data,n+3);
        assert(ok==(n==11+a) && selected==ok && e.activation==ok && e.other==!ok);
        if(n>=11+a) {
            data[13+a]=(uint8_t)(n-11-a);
            assert(p1_nq_notice(&e,&selected,data,n+3));
            assert(!p1_nq_notice(&e,&selected,data,n+2));
        }
        data[1]=3;data[6]=(uint8_t)a;
        assert(p1_nq_notice(&e,&selected,data,n+3)==(n==5+a));
    }
    printf("NCI 1 and 2, interleaved RF events, length bounds, address wake, data NACK, IRQ, controls, invalid headers and %u clock faults passed\n",faults);
}
