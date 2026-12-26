/* SIM registration only. One DMS online request with a finite RF window,
 * never a persistent mode, WDS, APN selection, voice call or SMS request.
 * Drive from the existing serialized QRTR client. All times in microseconds.
 * The diagnostic ends in low power without terminating iOS. */
#ifndef K20_P1_REGISTRATION_H
#define K20_P1_REGISTRATION_H
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
enum p1_reg_phase { P1_WAIT, P1_AUDITED, P1_OPENING, P1_OBSERVE, P1_CLOSING, P1_LOW, P1_ABORT };
enum p1_reg_action { P1_GET, P1_ONCE, P1_RESTORE };
enum p1_reg_reason { P1_NORMAL, P1_ENOUGH, P1_DEADLINE, P1_GUARD, P1_LOST, P1_REFUSED, P1_UNWIND,
                     P1_FW_DOWN, P1_FIRST_SERVICE };
struct p1_reg {
    uint64_t last,started,close_time,last_close;
    uint32_t reads,qualified,registered,returned,observations,seen_serving,seen_signal,seen_pair;
    int mode;
    enum p1_reg_phase phase;
    enum p1_reg_reason reason;
    uint8_t test,restriction,restores;
    bool acknowledged,confirmed,low_ack,checked,closing,first_service;
};
struct p1_reg_sample {
    uint64_t now;
    uint32_t serving,signals,pair;
    int temperature;
    bool ready,registered,signal,settled;
};
/* An acquired signal may span the next poll's first reply. A serving
 * timeout, change of radio, missing SIM, low power or FW_DOWN revokes it. */
struct p1_rf_cache {
    uint64_t service_at,signal_at,mode_at;
    uint32_t serving,pair;
    int dbm;
    uint8_t radio,bars;
};
static bool p1_rf_recent(uint64_t now,uint64_t then,uint64_t max_age) {
    return then && now>=then && now-then<=max_age;
}
static unsigned p1_rf_visibility(const struct p1_rf_cache *s,uint64_t now,int mode,
                                bool healthy,bool sim,bool registered,uint8_t rat) {
    if(!healthy || !p1_rf_recent(now,s->service_at,6500000) ||
       !p1_rf_recent(now,s->mode_at,3500000))return 0;
    if(mode!=0 || !sim || !registered || !rat)return 1;
    if(s->radio!=rat || !s->pair || s->dbm < -150 || s->dbm > -30 ||
       !s->bars || s->bars>4 || !p1_rf_recent(now,s->signal_at,6500000))return 2;
    return 3;
}
static uint16_t p1_reg_le16(const uint8_t *p) { return p[0]|(uint16_t)p[1]<<8; }
/* Only use a successful matching DMS response. 0x11 is optional. Treat
 * hardware restriction as an absolute veto. Never act on unrecognized values. */
static bool p1_reg_dms(const uint8_t *p,size_t length,uint16_t transaction,uint16_t message,
                       int *mode,uint8_t *restriction) {
    if(!p || length<7 || !transaction || (message!=0x2d && message!=0x2e) ||
       p[0]!=2 || p1_reg_le16(p+1)!=transaction || p1_reg_le16(p+3)!=message ||
       p1_reg_le16(p+5)!=length-7)return false;
    uint8_t seen[32]={0};int value=-1;uint8_t forbid=2;bool ok=false;
    for(size_t at=7;at<length;) {
        if(length-at<3)return false;
        uint8_t type=p[at];size_t n=p1_reg_le16(p+at+1);at+=3;
        if(n>length-at || (seen[type>>3]&(1u<<(type&7))))return false;
        seen[type>>3]|=(uint8_t)(1u<<(type&7));
        if(type==2) {
            if(n!=4 || p1_reg_le16(p+at) || p1_reg_le16(p+at+2))return false;
            ok=true;
        } else if(type==1 && message==0x2d) {
            if(n!=1 || p[at]>7)return false;
            value=p[at];
        } else if(type==0x11 && message==0x2d) {
            if(n!=1 || p[at]>1)return false;
            forbid=p[at];
        } else if(type<0x10)return false;
        at+=n;
    }
    if(!ok || (message==0x2d && value<0))return false;
    *mode=value;*restriction=forbid;return true;
}
static void p1_reg_read(struct p1_reg *s,uint64_t now,int mode,uint8_t restriction) {
    bool fresh=s->reads && now>s->last && now-s->last<3500000;
    s->reads++;s->last=now;s->mode=mode;s->restriction=restriction;
    if (s->phase==P1_WAIT) {
        if(mode==1 && restriction!=1)s->qualified=fresh?s->qualified+1:1;
        else s->qualified=0;
    } else if(s->phase==P1_OPENING && s->acknowledged && mode==0 && restriction!=1) {
        s->confirmed=true;s->phase=P1_OBSERVE;
    } else if(s->phase==P1_CLOSING) {
        if(mode==1 && s->low_ack && now>s->last_close)s->returned=fresh?s->returned+1:1;
        else s->returned=0;
        if(s->returned>=2)s->phase=P1_LOW;
    }
}
static void p1_reg_close(struct p1_reg *s,uint64_t now,enum p1_reg_reason why) {
    if(s->phase==P1_OPENING || s->phase==P1_OBSERVE) {
        s->phase=P1_CLOSING;s->reason=why;s->close_time=now;s->returned=0;
    }
}
static enum p1_reg_action p1_reg_step(struct p1_reg *s,struct p1_reg_sample v) {
    if(s->test!=1 && s->test!=2)return P1_GET;
    bool fresh=s->reads && v.now>=s->last && v.now-s->last<=3500000;
    bool safe=fresh && v.ready && s->restriction!=1 && v.temperature>=5 && v.temperature<42;
    if(s->phase==P1_WAIT || s->phase==P1_OPENING) {
        s->seen_serving=v.serving;s->seen_signal=v.signals;s->seen_pair=v.pair;
    }
    if(s->phase==P1_WAIT && !s->closing && safe && s->qualified>=3 && s->mode==1 && !v.registered &&
       v.settled && v.serving>=2 && v.temperature<=40) {
        s->checked=true;
        if(s->test==1){s->phase=P1_AUDITED;return P1_GET;}
        s->started=v.now;s->phase=P1_OPENING;return P1_ONCE;
    }
    if(s->phase==P1_OPENING || s->phase==P1_OBSERVE) {
        if(s->closing)p1_reg_close(s,v.now,P1_UNWIND);
        else if(!safe || (s->mode!=0 && s->mode!=1))p1_reg_close(s,v.now,P1_GUARD);
        else if(v.now<s->started || v.now-s->started>=90000000 ||
                (s->phase==P1_OPENING && v.now-s->started>=15000000))p1_reg_close(s,v.now,P1_DEADLINE);
        else if(s->phase==P1_OBSERVE && s->mode!=0)p1_reg_close(s,v.now,P1_LOST);
        else if(s->phase==P1_OBSERVE) {
            if(!v.registered)s->registered=0;
            /* A notification is not a poll. Count a pair only once, after
             * BOTH supported replies arrived from the same NAS poll. */
            if(v.pair && v.pair!=s->seen_pair) {
                bool new_pair=v.serving>s->seen_serving && v.signals>s->seen_signal;
                if(v.pair!=s->seen_pair+1)s->registered=0;
                s->seen_pair=v.pair;s->seen_serving=v.serving;s->seen_signal=v.signals;
                s->observations++;
                if(v.registered && v.signal && new_pair)s->registered++;else s->registered=0;
            }
            if(s->first_service && v.registered)p1_reg_close(s,v.now,P1_FIRST_SERVICE);
            else if(s->registered>=5)p1_reg_close(s,v.now,P1_ENOUGH);
        }
    }
    if(s->phase==P1_CLOSING) {
        if(v.now<s->close_time || v.now-s->close_time>30000000)s->phase=P1_ABORT;
        else if(s->restores<3 && (!s->restores || (v.now-s->last_close>=7000000 && !(s->low_ack && s->mode==1)))) {
            s->restores++;s->low_ack=false;s->last_close=v.now;
            return P1_RESTORE;
        }
    }
    return P1_GET;
}
#endif
