/* The v02 NMEA String can contain an epoch of CR/LF separated records.
 * Count only complete checksum-verified lines. Never derive a coordinate
 * from this secondary channel. No sentence bytes leave the callback. */
#ifndef P1_LOC_BATCH_H
#define P1_LOC_BATCH_H
#include "p1-loc-extra.h"
enum { P1_LOC_GET_LOCK=0x3b, P1_LOC_GET_MODE=0x4b };
static inline size_t p1_loc_query(uint8_t *m,size_t cap,uint16_t tx,uint16_t id) {
    if (cap<7 || !tx || (id!=P1_LOC_GET_LOCK && id!=P1_LOC_GET_MODE)) return 0;
    m[0]=0;m[1]=(uint8_t)tx;m[2]=(uint8_t)(tx>>8);m[3]=(uint8_t)id;
    m[4]=m[5]=m[6]=0;return 7;
}
struct p1_nmea_epoch {unsigned good,bad,gsv,view,gga,used,valid,cn;};
static inline bool p1_nmea_uint(const uint8_t *p,size_t n,unsigned f,unsigned *out) {
    size_t a=7;unsigned v=0,j=1;
    for (;a<n && j<f;a++) if (p[a]==',') j++;
    if (a>=n || j!=f || p[a]<'0' || p[a]>'9') return false;
    for (unsigned l=0;a<n && p[a]!=',';a++) {
        if (++l>3 || p[a]<'0' || p[a]>'9') return false;
        v=v*10+(unsigned)(p[a]-'0');
    }
    *out=v;return true;
}
static inline bool p1_nmea_batch(const uint8_t *p,size_t n,struct p1_nmea_epoch *stats) {
    struct p1_nmea_epoch x={0};
    if (!n || n>16384) return false;
    for (size_t at=0;at<n;) {
        if (!p[at] || p[at]=='\r' || p[at]=='\n') {at++;continue;}
        size_t start=at++;
        while (at<n && p[at] && p[at]!='\r' && p[at]!='\n' && p[at]!='$') at++;
        size_t k=at-start;
        const uint8_t *s=p+start;unsigned view=0,val=0;bool gsv=false;
        if (!p1_nmea_view(s,k,&view,&gsv)) {x.bad++;continue;}
        x.good++;
        if (gsv) {
            x.gsv++;
            if (view>x.view) x.view=view;
            for (unsigned f=7;f<=19;f+=4)
                if (p1_nmea_uint(s,k-3,f,&val) && val>0 && val<=99) x.cn++;
        } else if (s[3]=='G' && s[4]=='G' && s[5]=='A') {
            x.gga++;
            if (p1_nmea_uint(s,k-3,6,&val) && (val==1 || val==2 || val==4 || val==5)) {
                x.valid++;
                if (p1_nmea_uint(s,k-3,7,&val) && val<=99 && val>x.used) x.used=val;
            }
        }
    }
    *stats=x;return x.good!=0;
}
#endif
