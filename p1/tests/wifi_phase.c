/* Driver RX routines. Replace hardware, callbacks and the clock only. */
#include <stdint.h>
#include <stdio.h>
#include <assert.h>
#include <string.h>
#include <stdbool.h>
#include <errno.h>
#define ELEMENTS_MOST @SIZE@
#define ETH_ALEN 6
#define IEEE80211_STA_ASSOC 3
#define RX_FLAG_DECRYPTED 4
#define IEEE80211_SKB_RXCB(skb) (skb)
#define ieee80211_is_robust_mgmt_frame(skb) ((skb)->flag!=0)
#define lx_wpa_mgmt(...) 0
#define lx_tell(...) ((void)0)
#define lx_os_option(...) 0
#define queue_work(...) ((void)0)
#define lx_os_net_link(...) ((void)0)
#define lx_os_station_lost(...) ((void)0)
#define frame_new(r,n,b) (*(b)=NULL,(struct sk_buff *)NULL)
#define management(r,b,k) ((void)(r),(void)(k),(b))
#define frame_send(...) ((void)0)
@DECL@
struct sk_buff { unsigned flag; };
struct vif { uint8_t addr[6]; };
struct lx_radio {
    struct vif *vif; void *sta;
    struct { uint8_t address[6]; } target;
    uint8_t auth_frame[1024],answer_elements[ELEMENTS_MOST];
    unsigned ignored_auth,ignored_assoc,p1_auth_rx,p1_auth_match,answer_length,auth_length;
    bool p1_trace,sae,joined,pairwise_key,restarting;
    int reached,last_error,expected_answer;
    volatile int answer;
    uint16_t aid,answer_status;
    uint8_t ba_asked;
    struct { bool start,amsdu; uint16_t size,timeout,ssn; uint8_t token; } ba[8];
};
static bool locked;
static unsigned wakes;
static uint64_t tick;
static bool radio_restarting(struct lx_radio *r){return r->restarting;}
static void lx_os_lock(void){assert(!locked);locked=true;}
static void lx_os_unlock(void){assert(locked);locked=false;}
static void lx_os_wakeup(const volatile void *a){assert(locked && a);wakes++;}
static void lx_os_sleep(const volatile void *a,uint64_t t){assert(locked && a);tick+=t;}
static uint64_t lx_os_nanoseconds(void){return tick;}
@METHODS@
static struct vif v={{2,1,2,3,4,5}};
static struct sk_buff skb;
static uint8_t ap[]={2,8,7,6,5,4};
static struct lx_radio station(void){
    struct lx_radio r={.sta=&v,.vif=&v,.p1_trace=true};
    memcpy(r.target.address,ap,6);wakes=0;tick=0;return r;
}
static void make(uint8_t *b,bool auth){
    memset(b,0,30); b[0]=auth?0xb0:0x10;
    memcpy(b+4,v.addr,6);memcpy(b+10,ap,6);memcpy(b+16,ap,6);
    if(auth)b[26]=2;
    else{b[28]=4;b[29]=0xc0;}
}
int main(void){
    uint8_t a[30],s[ELEMENTS_MOST+60];make(a,true);make(s,false);
    memset(s+30,0x9c,sizeof(s)-30);
    struct lx_radio r=station();
    old_received(&r,a,sizeof(a),&skb);
    assert(r.answer==ANSWER_AUTHENTICATED);r.answer=ANSWER_NONE;
    old_received(&r,a,sizeof(a),&skb);
    assert(r.answer==ANSWER_AUTHENTICATED && r.answer_status==0 && !r.aid && !r.answer_length);
    r=station();assert(answer_start(&r,ANSWER_AUTHENTICATED));
    management_received(&r,s,sizeof(s),&skb);
    assert(!r.answer && r.ignored_assoc==1 && !r.aid);
    management_received(&r,a,sizeof(a),&skb);assert(answer_wait(&r,500)==ANSWER_AUTHENTICATED);
    assert(answer_start(&r,ANSWER_ASSOCIATED));
    management_received(&r,a,sizeof(a),&skb);assert(!r.answer && r.ignored_auth==1);
    management_received(&r,s,sizeof(s),&skb);assert(r.aid==4 && r.answer_length==ELEMENTS_MOST);
    s[28]=7;s[30]=0;management_received(&r,s,sizeof(s),&skb);
    assert(r.ignored_assoc==2 && r.aid==4 && r.answer_elements[0]==0x9c);
    assert(answer_wait(&r,500)==ANSWER_ASSOCIATED && wakes==2 && !tick);
    s[0]=0xc0;s[24]=3;management_received(&r,s,26,&skb);
    assert(!answer_start(&r,ANSWER_ASSOCIATED) && r.answer==ANSWER_GONE);
    management_received(&r,a,30,&skb);assert(r.answer==ANSWER_GONE);
    r=station();r.restarting=true;assert(!answer_start(&r,ANSWER_AUTHENTICATED));
    r=station();assert(answer_start(&r,ANSWER_AUTHENTICATED));
    assert(answer_wait(&r,500)==ANSWER_NONE && tick==500000000 && !r.expected_answer);
    management_received(&r,a,30,&skb);assert(!r.answer && !wakes);
    unsigned cases=0;
    for(unsigned i=0;i<8192;i++){
        unsigned n=i&63; bool auth=i&64,expect=i&128,failed=i&256;
        unsigned change=i>>9;
        r=station();make(s,auth);assert(answer_start(&r,expect?ANSWER_AUTHENTICATED:ANSWER_ASSOCIATED));
        if(failed)s[auth?28:26]=17;
        if(change>=1 && change<=6)s[3+change]^=1;
        if(change>=7 && change<=12)s[9+change]^=1;
        if(change==13)s[10]^=1;
        if(change==14)s[24]^=1;
        if(change==15)s[27]^=1;
        bool ok=n>=30 && auth==expect && (change==0 || (change>=14 && !auth));
        management_received(&r,s,n,&skb);
        assert(wakes==(unsigned)ok && !locked);
        if(!ok)assert(!r.answer && !r.answer_length && !r.aid);
        else if(failed || change==15)assert(r.answer==ANSWER_REFUSED && !r.aid && !r.answer_length);
        else if(auth)assert(r.answer==ANSWER_AUTHENTICATED);
        else assert(r.answer==ANSWER_ASSOCIATED && r.aid==4 && r.answer_length==n-30);
        ++cases;
    }
    printf("%u\n",cases);
}
