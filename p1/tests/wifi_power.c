#include <limits.h>
#include <stdio.h>
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
typedef uint32_t u32;
struct ieee80211_vif { struct { @FIELD@ } bss_conf; };
struct lx_radio {
    bool p1_trace;
    unsigned p1_auth_ack,p1_auth_freed,p1_auth_unack;
};
static unsigned announced;
static void lx_tell(const char *n) {assert(!strcmp(n,"P1txinit: unconfigured=1\n"));announced++;}
static void init(struct lx_radio *radio,struct ieee80211_vif *vif) {
    @INIT@
}
struct ath10k_vif { int txpower; };
struct params { unsigned txpower_limit2g,txpower_limit5g; };
struct ath10k {
    struct {struct params *pdev_param;} wmi;
    struct ath10k_vif arvifs[1];
    int tx_power_2g_limit,tx_power_5g_limit;
    bool connected;
};
#define lockdep_assert_held(x) ((void)0)
#define ath10k_dbg(...) ((void)0)
#define ath10k_warn(...) ((void)0)
#define min(a,b) ((a)<(b)?(a):(b))
#define list_for_each_entry(v,p,f) for(v=*(p);v<*(p)+1;++v)
static unsigned calls,limit[2];
static bool ath10k_mac_is_connected(struct ath10k *ar) { return ar->connected; }
static int ath10k_wmi_pdev_set_param(struct ath10k *ar,unsigned id,unsigned v) {
    assert(ar && id<2 && id==calls);
    limit[calls++]=v;return 0;
}
@SETUP@
@RECALC@
struct sk_buff { unsigned len; uint8_t *data; };
enum {IEEE80211_TX_CTL_HW_80211_ENCAP=1,IEEE80211_TX_CTL_NO_ACK=2,IEEE80211_TX_STAT_ACK=4};
@AUTH@
int main(void) {
    struct params params={0,1};
    struct ath10k ar={.wmi={&params}};
    for (unsigned tracing=0;tracing<2;tracing++) {
        struct lx_radio r={.p1_trace=tracing};
        struct ieee80211_vif vif={0};
        ar.arvifs[0].txpower=vif.bss_conf.txpower;calls=0;
        assert(!ath10k_mac_txpower_recalc(&ar) && calls==2 && !limit[0] && !limit[1]);
        announced=0;init(&r,&vif);calls=0;
        ar.arvifs[0].txpower=vif.bss_conf.txpower;
        assert(ar.arvifs[0].txpower==INT_MIN && announced==tracing);
        assert(!ath10k_mac_txpower_recalc(&ar) && calls==0);
    }
    ar.connected=true;ar.tx_power_2g_limit=9;ar.tx_power_5g_limit=13;
    for(int n=0;n<=30;n++){
        ar.arvifs[0].txpower=n;calls=0;
        assert(!ath10k_mac_txpower_recalc(&ar) && calls==2);
        assert(limit[0]==(unsigned)min(2*n,9) && limit[1]==(unsigned)min(2*n,13));
    }
    unsigned cases=0;
    for(unsigned trace=0;trace<2;trace++)
    for(unsigned flags=0;flags<8;flags++)
    for(unsigned free=0;free<2;free++)
    for(unsigned auth=0;auth<2;auth++)
    for(unsigned n=0;n<32;n++){
        struct lx_radio r={.p1_trace=trace};
        uint8_t d[32]={auth?0xb0:0x08};
        struct sk_buff skb={n,n?d:NULL};
        p1_auth_status(&r,&skb,free,flags);
        bool valid=trace && !(flags&1) && n>=24 && auth;
        assert(r.p1_auth_ack+r.p1_auth_freed+r.p1_auth_unack==valid);
        assert(r.p1_auth_freed==(valid && free));
        assert(r.p1_auth_ack==(valid && !free && (flags&4) && !(flags&2)));
        cases++;
    }
    printf("%u\n",cases);
}
