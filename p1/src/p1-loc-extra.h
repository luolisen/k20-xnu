/* LOC-only standalone operation and UTC from the calibrated PM8150 clock.
 * No server, assistance download, guessed location, NMEA output or DMS change. */
#ifndef P1_LOC_EXTRA_H
#define P1_LOC_EXTRA_H
enum { P1_LOC_NMEA=0x26, P1_LOC_TIME=0x38, P1_LOC_MODE=0x4a };
static inline size_t p1_loc_setup(uint8_t *m,size_t room,uint16_t tx,uint16_t msg,uint64_t ms) {
    if (!tx || (msg!=P1_LOC_TIME && msg!=P1_LOC_MODE) || (msg==P1_LOC_TIME && !ms)) return 0;
    unsigned n=msg==P1_LOC_TIME?18u:7u;
    if (room<n+7) return 0;
    m[0]=0;m[1]=(uint8_t)tx;m[2]=(uint8_t)(tx>>8);m[3]=(uint8_t)msg;m[4]=0;m[5]=(uint8_t)n;m[6]=0;
    m[7]=1;m[8]=msg==P1_LOC_TIME?8:4;m[9]=0;
    if (msg==P1_LOC_MODE) {m[10]=4;m[11]=m[12]=m[13]=0;}
    else {
        for (unsigned i=0;i<8;i++) m[10+i]=(uint8_t)(ms>>(8*i));
        m[18]=2;m[19]=4;m[20]=0;
        /* Conservative 10 s uncertainty, exceeding RTC boot quantization
         * and the recent Mac/handset clock comparison. */
        m[21]=0x10;m[22]=0x27;m[23]=m[24]=0;
    }
    return n+7;
}
static inline int p1_nmea_hex(uint8_t b) {
    if (b>='0' && b<='9') return b-'0';
    if (b>='A' && b<='F') return b-'A'+10;
    if (b>='a' && b<='f') return b-'a'+10;
    return -1;
}
/* GSV counts are per-talker views, not a union, not satellites in a fix. */
static inline bool p1_nmea_view(const uint8_t *s,size_t n,unsigned *count,bool *gsv) {
    *gsv=false;*count=0;
    while (n && (s[n-1]=='\r' || s[n-1]=='\n' || s[n-1]==0)) n--;
    if (n<10 || n>4095 || s[0]!='$' || s[6]!=',' || s[n-3]!='*') return false;
    int a=p1_nmea_hex(s[n-2]),b=p1_nmea_hex(s[n-1]);unsigned x=0;
    if (a<0 || b<0) return false;
    for (size_t i=1;i<n-3;i++) {if (s[i]<32 || s[i]>126 || s[i]=='*') return false;x^=s[i];}
    if (x!=(unsigned)(a*16+b)) return false;
    if (s[3]!='G' || s[4]!='S' || s[5]!='V') return true;
    size_t at=7;
    for (unsigned field=0;field<3;field++) {
        unsigned v=0,digits=0;
        while (at<n-3 && s[at]!=',') {
            if (++digits>3 || s[at]<'0' || s[at]>'9') return false;
            v=v*10+(unsigned)(s[at++]-'0');
        }
        if (!digits || (field<2 && (!v || at==n-3))) return false;
        if (field==2) {*count=v;*gsv=true;}
        at++;
    }
    return true;
}
#endif
