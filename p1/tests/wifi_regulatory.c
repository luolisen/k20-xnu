#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <assert.h>
#include <string.h>
#include <stdlib.h>
#define BIT(i) (1u << (i))
#define __packed __attribute__((packed))
#define CONFIG_ATH10K_SNOC 1
#define ieee80211_regdomain linuxkpi_ieee80211_regdomain
#define ieee80211_channel linuxkpi_ieee80211_channel
/* The pinned FreeBSD alpha2[2] holds two country bytes with no terminator. */
#pragma clang diagnostic push
#if __has_warning("-Wunterminated-string-initialization")
#pragma clang diagnostic ignored "-Wunterminated-string-initialization"
#endif
@TABLES@
#pragma clang diagnostic pop
struct ieee80211_supported_band { struct ieee80211_channel *channels; int n_channels; };
struct lx_radio { bool registered,kept,p1_trace; };
struct wiphy { struct lx_radio *priv; unsigned regulatory_flags; struct ieee80211_supported_band *bands[NUM_NL80211_BANDS]; };
static void lx_tell(const char *s,...) { assert(strstr(s,"P1reg: ")); }
@METHODS@
int main(void) {
    struct ieee80211_channel ch[41],copy[41];
    assert(sizeof(ath10k_2ghz_channels)+sizeof(ath10k_5ghz_channels)==sizeof(ch));
    memcpy(ch,ath10k_2ghz_channels,sizeof(ath10k_2ghz_channels));
    memcpy(ch+14,ath10k_5ghz_channels,sizeof(ath10k_5ghz_channels));
    struct ieee80211_supported_band a={ch,14},b={ch+14,27};
    struct lx_radio radio={.p1_trace=true};
    struct wiphy w={.priv=&radio,.regulatory_flags=REGULATORY_STRICT_REG,.bands={&a,&b}};
    wiphy_apply_custom_regulatory(&w,&ath_world_regdom_64);
    assert(radio.kept && w.regulatory_flags==(REGULATORY_STRICT_REG|REGULATORY_CUSTOM_REG));
    int n[2]={0};
    for(int i=0;i<41;i++){
        struct ieee80211_channel *c=&ch[i];int f=c->center_freq;
        bool allow=(f>=2412&&f<=2462)||(f>=5150&&f<=5350)||(f>=5725&&f<=5850);
        assert(c->flags==c->orig_flags && c->max_power==c->orig_mpwr);
        assert(!(c->flags & IEEE80211_CHAN_DISABLED)==allow);
        if(!allow)continue;
        ++n[c->band];
        assert(c->max_power==(i<14?20:30) && c->max_power==c->max_reg_power);
        assert(!!(c->flags & IEEE80211_CHAN_NO_IR)==(i>=14));
        assert(!!(c->flags & IEEE80211_CHAN_NO_80MHZ)==(i<14));
        assert(c->flags & IEEE80211_CHAN_NO_160MHZ);
    }
    memcpy(copy,ch,sizeof(ch));
    wiphy_apply_custom_regulatory(&w,&ath_world_regdom_64);
    assert(!memcmp(ch,copy,sizeof(ch)));
    radio.registered=true;
    wiphy_apply_custom_regulatory(&w,NULL);
    assert(!memcmp(ch,copy,sizeof(ch)));
    radio.registered=false;
    wiphy_apply_custom_regulatory(&w,NULL);
    for(int i=0;i<41;i++)assert(ch[i].flags & IEEE80211_CHAN_DISABLED);
    struct ieee80211_regdomain *d=calloc(1,sizeof(*d)+2*sizeof(d->reg_rules[0]));
    assert(d);d->n_reg_rules=1;
    struct ieee80211_reg_rule *r=d->reg_rules;
    unsigned cases=0;
    for(unsigned i=0;i<8192;i++){
        struct ieee80211_channel c=ath10k_2ghz_channels[10];
        c.flags=i&31;c.max_power=(i>>5)&31;
        *r=ath_world_regdom_64.reg_rules[0];
        r->flags=(i&1024?NL80211_RRF_DFS:0)|(i&2048?NL80211_RRF_NO_IR:0);
        if(i&4096)r->freq_range.max_bandwidth_khz=20000;
        lx_ath_channel(&c,d);
        assert((c.flags&(i&31))==(i&31) && c.max_power<=20 && c.max_power<=(int)((i>>5)&31));
        assert(c.max_reg_power==20 && c.orig_flags==c.flags && c.orig_mpwr==c.max_power);
        if(i&4096)assert((c.flags&IEEE80211_CHAN_NO_HT40)==IEEE80211_CHAN_NO_HT40);
        if(i&1024)assert(c.flags&IEEE80211_CHAN_RADAR);
        if(i&3072)assert(c.flags&IEEE80211_CHAN_NO_IR);
        cases++;
    }
    for(int v=0;v<8;v++){
        struct ieee80211_channel c=ath10k_2ghz_channels[10];
        *r=ath_world_regdom_64.reg_rules[0];
        if(v==0)--r->freq_range.end_freq_khz;
        if(v==1)r->freq_range.max_bandwidth_khz=19999;
        if(v==2)r->flags=NL80211_RRF_NO_OFDM;
        if(v==3)r->flags=NL80211_RRF_PSD;
        if(v==4)r->power_rule.max_eirp=-1;
        if(v==5)r->power_rule.max_eirp=6400;
        if(v==6)c.center_freq=UINT32_MAX;
        if(v==7)d->n_reg_rules=0;
        lx_ath_channel(&c,d);assert(c.flags&IEEE80211_CHAN_DISABLED);
        if(v==2)assert(c.flags&IEEE80211_CHAN_NO_OFDM);
    }
    d->n_reg_rules=2;r[0]=r[1]=ath_world_regdom_64.reg_rules[0];
    r[0].power_rule.max_eirp=1350;r[1].flags=NL80211_RRF_NO_IR|NL80211_RRF_NO_HT40PLUS;
    struct ieee80211_channel c=ath10k_2ghz_channels[10];
    lx_ath_channel(&c,d);assert(c.max_reg_power==13 && c.max_power==13 && (c.flags&IEEE80211_CHAN_NO_IR)
        && (c.flags&IEEE80211_CHAN_NO_HT40PLUS));
    free(d);printf("41 %d %d %u\n",n[0],n[1],cases);
}
