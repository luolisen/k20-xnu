/* QMI LOC v02, wire definitions checked by gnss_inputs.py. No floats in XNU.
 * DMS, NAS and WDS are outside this client. */
#ifndef P1_LOC_WIRE_H
#define P1_LOC_WIRE_H
#include "p1-loc-batch.h"
enum { P1_LOC_SERVICE=16, P1_LOC_FIELDS=0x1f, P1_LOC_REG=0x21, P1_LOC_START=0x22, P1_LOC_STOP=0x23,
       P1_LOC_POS=0x24, P1_LOC_SV=0x25, P1_LOC_ENGINE=0x2b, P1_LOC_MEAS=0x86, P1_LOC_REPORTS=0x88, P1_LOC_SESSION=1,
       P1_LOC_ORIGIN=0x36, P1_LOC_VALIDITY=0x37, P1_LOC_SYSTEMS=0xbf, P1_LOC_XTRA=0xa7,
       P1_LOC_MSGS=0x1e, P1_LOC_CRITERIA=0x33, P1_LOC_GET_LPM=0x41,
       P1_LOC_PART_BYTES=1024, P1_LOC_XTRA_OVERHEAD=29 };
struct p1_loc_capabilities {
    uint32_t max_file,chunk,servers,https,provider,format,board_domains,board_urls;
    uint32_t known,enabled,unsupported,disabled,other;
    uint64_t since;
    uint16_t hours;
    bool lpm_present,lpm;
    uint32_t criteria,accuracy,intermediate,interval,timeout,power,between;
};
struct p1_loc_event {
    uint32_t services[3];
    uint16_t map_bytes;
    uint16_t request_mask;
    uint8_t request_bytes;
    uint32_t status,tech,accuracy,engine,visible,tracking,signal,used;
    uint64_t utc,lat,lon;
    uint16_t message,tx,result,error;
    uint8_t kind,session;
    bool coords,valid,has_status,has_session,listed,has_value;
    uint32_t value,cn_valid,sv_flags,search;
    bool expanded,nmea_long;
    struct p1_nmea_epoch epoch;
    uint32_t constellation,observations,tracking_meas,fresh,cn10,excluded,clocks,metrics,meas_signal;
    uint32_t eph,alm,sv_systems,track_systems,code,edge,ms_known;
    int32_t agc100,bp100;
    bool has_signal_type,has_agc_state;
    uint64_t signal_type;
    uint32_t agc_state;
    uint8_t part,parts;
    uint16_t orbit_part;
    uint64_t orbit_mask;
    bool has_orbit_part;
    struct p1_loc_capabilities caps;
};
static inline bool p1_loc_readonly(uint16_t msg) {
    return msg==P1_LOC_ORIGIN || msg==P1_LOC_VALIDITY || msg==P1_LOC_SYSTEMS ||
           msg==P1_LOC_GET_LPM || msg==P1_LOC_CRITERIA;
}
static inline size_t p1_loc_read_request(uint8_t *m,size_t cap,uint16_t tx,uint16_t msg) {
    if ((!p1_loc_readonly(msg) && msg!=P1_LOC_MSGS) || !tx || cap<7) return 0;
    m[0]=0;m[1]=(uint8_t)tx;m[2]=(uint8_t)(tx>>8);m[3]=(uint8_t)msg;m[4]=m[5]=m[6]=0;
    return 7;
}
/* Only compare exact public service names. No arbitrary URL is logged,
 * retained or used as a download target. Unrecognized URLs remain unknown. */
static inline bool p1_loc_servers(struct p1_loc_capabilities *c,const uint8_t *p,unsigned n) {
    if (!n || p[0]>3) return false;
    c->servers=p[0];
    unsigned pos=1;
    for (unsigned i=0;i<c->servers;i++) {
        if (pos>=n) return false;
        unsigned len=p[pos++];
        if (len>n-pos) return false;
        const uint8_t *s=p+pos;pos+=len;
        if (len && !s[len-1]) len--;
        unsigned prefix=0;
        if (len>=8 && !memcmp(s,"https://",8)) {prefix=8;c->https|=1u<<i;}
        else if (len>=7 && !memcmp(s,"http://",7)) prefix=7;
        if (!prefix || len-prefix<10) continue;
        s+=prefix;len-=prefix;
        /* Native SM8150 vendor client. An unknown filename is never a match.
         * IDs 9..11 encode path1..path3. Formats 4 and 7 are distinct. */
        if (prefix==8 && len>=20 && !memcmp(s,"path",4) && s[4]>='1' && s[4]<='3' &&
            !memcmp(s+5,".xtracloud.net/",15)) {
            c->board_domains|=1u<<i;
            const char *name[]={"xtra3grcej.bin","xtra3Mgrbeji.bin","xtra3Mgrcej.bin"};
            for (unsigned k=0;k<3;k++) {
                if (len-20!=strlen(name[k]) || memcmp(s+20,name[k],len-20)) continue;
                c->board_urls|=1u<<i;
                c->provider|=(8u+(unsigned)(s[4]-'0'))<<(i*4);
                c->format|=(k?6u+k:4u)<<(i*4);
            }
            continue;
        }
        if (memcmp(s,"xtrapath",8) || s[8]<'1' || s[8]>'3') continue;
        unsigned id=s[8]-'0';
        s+=9;len-=9;
        const char *domains[]={".izatcloud.net/",".xtracloud.net/"};
        const char *files[]={"xtra.bin","xtra2.bin","xtra3grc.bin","xtra3grcej.bin","xtra3grcjs.bin","xtra3grcejh.bin"};
        for (unsigned dom=0;dom<2;dom++) {
            unsigned d=(unsigned)strlen(domains[dom]);
            if (len<=d || memcmp(s,domains[dom],d)) continue;
            for (unsigned k=0;k<sizeof(files)/sizeof(files[0]);k++) {
                if (len-d!=strlen(files[k]) || memcmp(s+d,files[k],len-d)) continue;
                c->provider|=(id+4*dom)<<(i*4);c->format|=(k+1)<<(i*4);
            }
        }
    }
    return pos==n;
}
/* Qualcomm LocApiV02::convertJammerIndicator tests bpMetricDb, then
 * reports -bpMetricDb / 100. Keep the raw AGC lane separate. */
static inline bool p1_loc_metric_ok(int32_t value) {
    return value!=0x7fffffff;
}
/* A 255 s positionReportTimeout ends one fix request. In periodic mode
 * observe the next report before deciding whether the session went idle. */
struct p1_loc_cycle {
    uint64_t awaiting;
    unsigned timeouts,continued,restarts;
    bool restart;
};
static inline bool p1_loc_cycle_report(struct p1_loc_cycle *c,uint32_t status,uint64_t now) {
    if (status>1 && status!=3) {c->awaiting=0;return false;}
    if (c->awaiting) c->continued++;
    c->awaiting=0;
    if (status==3) { c->timeouts++; c->awaiting=now; }
    return true;
}
static inline bool p1_loc_cycle_idle(struct p1_loc_cycle *c,uint64_t now) {
    if (!c->awaiting || now<c->awaiting || now-c->awaiting<8000000ull) return false;
    c->awaiting=0;
    c->restart=c->restarts<2;
    return true;
}
static inline uint16_t p1_loc_u16(const uint8_t *p) {
    return (uint16_t)(p[0]|(uint16_t)p[1]<<8);
}
static inline uint32_t p1_loc_u32(const uint8_t *p) {
    return p1_loc_u16(p)|(uint32_t)p1_loc_u16(p+2)<<16;
}
static inline uint64_t p1_loc_u64(const uint8_t *p) {
    return p1_loc_u32(p)|(uint64_t)p1_loc_u32(p+4)<<32;
}
/* Only the complete three-URL roster found in this board's modem image.
 * No identifiers, approximate positions or network sessions are needed. */
static inline bool p1_loc_modem_urls(const struct p1_loc_capabilities *c) {
    if (c->servers!=3 || c->https!=7 || c->board_urls!=7 || c->format!=0x888) return false;
    unsigned ids=0;
    for (unsigned i=0;i<3;i++) {
        unsigned id=(c->provider>>(4*i))&15;
        if (id<9 || id>11) return false;
        ids|=1u<<(id-9);
    }
    return ids==7;
}
static inline unsigned p1_loc_orbits(const uint8_t *file,uint64_t size,uint64_t now) {
    if (!file || size<24+1024 || size>24+131072 || memcmp(file,"P1XTRA01",8) ||
        p1_loc_u32(file+16)!=size-24 || p1_loc_u32(file+20)!=8) return 0;
    uint64_t modified=p1_loc_u64(file+8);
    if (!modified || now<modified || now-modified>21600) return 0;
    return (unsigned)(size-24);
}
static inline void p1_loc_set16(uint8_t *m,unsigned x) {
    m[0]=(uint8_t)x;m[1]=(uint8_t)(x>>8);
}
static inline size_t p1_loc_transfer(uint8_t *m,size_t capacity,uint16_t tx,const uint8_t *data,
                                    unsigned size,unsigned part) {
    if (!m || !tx || !data || size<1024 || size>131072 || !part || part>(size+1023)/1024) return 0;
    unsigned offset=(part-1)*1024;
    unsigned n=size-offset>1024?1024:size-offset;
    if (capacity<P1_LOC_XTRA_OVERHEAD+n) return 0;
    m[0]=0;p1_loc_set16(m+1,tx);p1_loc_set16(m+3,P1_LOC_XTRA);
    p1_loc_set16(m+5,n+P1_LOC_XTRA_OVERHEAD-7);
    m[7]=1;p1_loc_set16(m+8,4);
    p1_loc_set16(m+10,size);p1_loc_set16(m+12,size>>16);
    m[14]=2;p1_loc_set16(m+15,2);p1_loc_set16(m+17,(size+1023)/1024);
    m[19]=3;p1_loc_set16(m+20,2);p1_loc_set16(m+22,part);
    m[24]=4;p1_loc_set16(m+25,n+2);p1_loc_set16(m+27,n);
    memcpy(m+P1_LOC_XTRA_OVERHEAD,data+offset,n);
    return P1_LOC_XTRA_OVERHEAD+n;
}
/* QMI_LOC_SET_GNSS_CONSTELL_REPORT_CONFIG. Per-client report mask
 * only, without touching the constellation engine or aiding data. */
static inline size_t p1_loc_reports(uint8_t *out,size_t room,uint16_t tx,bool enable) {
    if (!tx || room<18) return 0;
    uint8_t msg[18]={0,(uint8_t)tx,(uint8_t)(tx>>8),P1_LOC_REPORTS,0,11,0,0x10,8,0};
    if (enable) msg[10]=0x1f; /* GPS, GLO, BDS, GAL, QZSS */
    for (unsigned i=0;i<sizeof(msg);i++) out[i]=msg[i];
    return sizeof(msg);
}
static inline size_t p1_loc_request(uint8_t *out,size_t room,uint16_t tx,uint16_t msg,bool off) {
    /* Register position + SV + engine, no raw NMEA, no network requests.
     * Periodic standalone client with a one-second reporting interval.
     * No change to the persistent or global operation mode. */
    static const uint8_t reg[]={1,8,0,0x83,0,0,0,0,0,0,0};
    /* Horizontal accuracy defaults to LOW without TLV 0x11. */
    static const uint8_t start[]={1,1,0,P1_LOC_SESSION,0x10,4,0,1,0,0,0,0x11,4,0,3,0,0,0,
                                  0x12,4,0,1,0,0,0,0x13,4,0,0xe8,3,0,0};
    const uint8_t *bytes=msg==P1_LOC_REG?reg:start;
    size_t n=msg==P1_LOC_REG?sizeof(reg):msg==P1_LOC_START?sizeof(start):msg==P1_LOC_STOP?4:0;
    if (!tx || !n || room<7+n || (off && msg!=P1_LOC_REG)) return 0;
    out[0]=0;out[1]=(uint8_t)tx;out[2]=(uint8_t)(tx>>8);out[3]=(uint8_t)msg;
    out[4]=0;out[5]=(uint8_t)n;out[6]=0;
    for (size_t i=0;i<n;i++) out[7+i]=bytes[i];
    if (off) out[10]=0;
    return 7+n;
}
/* QMI's common GET_SUPPORTED_FIELDS. Only the modem's optional request
 * bitmap for LOC START may select the non-duty-cycled GNSS receiver.
 * Bit zero is TLV 0x10, so START powerMode (0x1a) is bit 10. */
static inline size_t p1_loc_start_fields(uint8_t *out,size_t room,uint16_t tx) {
    const uint8_t msg[]={0,(uint8_t)tx,(uint8_t)(tx>>8),P1_LOC_FIELDS,0,5,0,
                         1,2,0,P1_LOC_START,0};
    if (!tx || room<sizeof(msg)) return 0;
    memcpy(out,msg,sizeof(msg));return sizeof(msg);
}
static inline bool p1_loc_advertised(const struct p1_loc_event *e,unsigned msg) {
    return e->kind==2 && e->message==P1_LOC_MSGS && !e->result && !e->error &&
        msg<96 && msg/8<e->map_bytes && (e->services[msg/32]&(1u<<(msg%32)));
}
static inline bool p1_loc_can_m1(const struct p1_loc_event *e) {
    return e->kind==2 && e->message==P1_LOC_FIELDS && !e->result && !e->error &&
        e->request_bytes>=2 && (e->request_mask&(1u<<(0x1a-0x10)));
}
static inline size_t p1_loc_m1_start(uint8_t *out,size_t room,uint16_t tx) {
    /* qmiLocPowerModeStructT_v02: M1, timeBetweenMeasurement ignored.
     * This option belongs to this session and expires at STOP. */
    static const uint8_t tlv[]={0x1a,8,0,1,0,0,0,0,0,0,0};
    if (room<39+sizeof(tlv)) return 0;
    size_t n=p1_loc_request(out,room,tx,P1_LOC_START,false);
    if (n!=39) return 0;
    memcpy(out+n,tlv,sizeof(tlv));p1_loc_set16(out+5,n+sizeof(tlv)-7);
    return n+sizeof(tlv);
}
static inline bool p1_loc_parse(const uint8_t *m,size_t n,struct p1_loc_event *out) {
    if (n<7 || n-7!=p1_loc_u16(m+5) || (m[0]!=2 && m[0]!=4)) return false;
    struct p1_loc_event e={0};
    e.kind=m[0];e.message=p1_loc_u16(m+3);e.tx=p1_loc_u16(m+1);
    uint32_t seen[8]={0};
    const uint8_t *sentences=NULL;
    unsigned sentence_bytes=0;
    for (size_t at=7;at<n;) {
        if (n-at<3) return false;
        unsigned t=m[at],len=p1_loc_u16(m+at+1);at+=3;
        uint32_t mask=1u<<(t&31);
        if (len>n-at || (seen[t>>5]&mask)) return false;
        seen[t>>5]|=mask;
        const uint8_t *p=m+at;at+=len;
        if (e.kind==2) {
            if (t==2) {
                if (len!=4) return false;
                e.result=p1_loc_u16(p);e.error=p1_loc_u16(p+2);
            } else if (e.message==P1_LOC_MSGS && t==0x10) {
                if (len<2 || p1_loc_u16(p)>8192 || len!=2u+p1_loc_u16(p)) return false;
                e.map_bytes=p1_loc_u16(p);
                for (unsigned i=0;i<e.map_bytes && i<sizeof(e.services);i++)
                    e.services[i/4]|=(uint32_t)p[i+2]<<(8*(i%4));
            } else if (e.message==P1_LOC_FIELDS && t>=0x10 && t<=0x12) {
                if (!len || p[0]>32 || len!=1u+p[0]) return false;
                if (t==0x10) {
                    e.request_bytes=p[0];
                    if(p[0])e.request_mask=p[1];
                    if(p[0]>=2)e.request_mask|=(uint16_t)p[2]<<8;
                }
            }
        } else if ((p1_loc_readonly(e.message) || e.message==P1_LOC_XTRA || e.message==P1_LOC_REPORTS || e.message==P1_LOC_MODE || e.message==P1_LOC_TIME || e.message==P1_LOC_GET_LOCK || e.message==P1_LOC_GET_MODE) && t==1) {
            if (len!=4) return false;
            e.status=p1_loc_u32(p);e.has_status=true;
        } else if (e.message==P1_LOC_XTRA && t==0x10) {
            if (len!=2 || !p1_loc_u16(p)) return false;
            e.has_orbit_part=true;e.orbit_part=p1_loc_u16(p);
        } else if (e.message==P1_LOC_XTRA && t==0x11) {
            if (len!=8) return false;
            e.orbit_mask=p1_loc_u64(p);
        } else if (e.message==P1_LOC_ORIGIN && t==0x10) {
            if (len!=8) return false;
            e.caps.max_file=p1_loc_u32(p);e.caps.chunk=p1_loc_u32(p+4);
        } else if (e.message==P1_LOC_ORIGIN && t==0x11) {
            if (!p1_loc_servers(&e.caps,p,len)) return false;
        } else if (e.message==P1_LOC_VALIDITY && t==0x10) {
            if (len!=10) return false;
            e.caps.since=p1_loc_u64(p);e.caps.hours=p1_loc_u16(p+8);
        } else if (e.message==P1_LOC_CRITERIA && ((t>=0x10 && t<=0x12) || t==0x16 || t==0x18)) {
            if (len!=(t==0x18?8:4)) return false;
            e.caps.criteria|=1u<<(t-0x10);
            if (t==0x10)e.caps.accuracy=p1_loc_u32(p);
            if (t==0x11)e.caps.intermediate=p1_loc_u32(p);
            if (t==0x12)e.caps.interval=p1_loc_u32(p);
            if (t==0x16)e.caps.timeout=p1_loc_u32(p);
            if (t==0x18){e.caps.power=p1_loc_u32(p);e.caps.between=p1_loc_u32(p+4);}
        } else if (e.message==P1_LOC_GET_LPM && t==0x10) {
            if (len!=1 || p[0]>1) return false;
            e.caps.lpm_present=true;e.caps.lpm=p[0]!=0;
        } else if (e.message==P1_LOC_SYSTEMS && t>=0x10 && t<=0x15) {
            if (len!=4) return false;
            uint32_t bit=1u<<(t-0x10),v=p1_loc_u32(p);
            e.caps.known|=bit;
            if (v<=2) e.caps.enabled|=bit;
            else if (v==100) e.caps.unsupported|=bit;
            else if (v>=101 && v<=103) e.caps.disabled|=bit;
            else e.caps.other|=bit;
        } else if ((e.message==P1_LOC_GET_LOCK || e.message==P1_LOC_GET_MODE) && t==0x10) {
            if (len!=4) return false;
            e.value=p1_loc_u32(p);e.has_value=true;
        } else if (e.message==P1_LOC_NMEA && (t==1 || t==0x10)) {
            /* Qualcomm v02 permits an empty mandatory nmea field followed
             * by expandedNmea (or the reverse order). Never double count. */
            if (len>(t==1?200u:4095u)) return false;
            if (len && !(len==1 && !p[0])) {
                if (sentences) return false;
                sentences=p;sentence_bytes=len;e.nmea_long=t==0x10;
            }
        } else if (e.message==P1_LOC_ENGINE && t==1) {
            if (len!=4) return false;
            e.engine=p1_loc_u32(p);
        } else if (e.message==P1_LOC_SV && (t==0x10 || t==0x11)) {
            unsigned stride=t==0x10?28u:29u;
            if (!len || p[0]>(t==0x10?80u:176u) || len!=1u+stride*p[0]) return false;
            /* The expanded record appends gloFrequency. The normal array
             * may describe the same satellites. Prefer the expanded view. */
            if (e.expanded || (t==0x11 && !p[0] && e.listed)) continue;
            e.expanded=t==0x11 && p[0];e.visible=p[0];e.listed=true;
            e.cn_valid=e.sv_flags=e.search=e.tracking=e.signal=0;
            e.eph=e.alm=e.sv_systems=e.track_systems=0;
            for (unsigned i=0;i<e.visible;i++) {
                const uint8_t *sv=p+1+stride*i;
                uint32_t flags=p1_loc_u32(sv),cn=p1_loc_u32(sv+24);
                uint32_t sys=p1_loc_u32(sv+4);
                unsigned bit=(flags&1) && sys && sys<=8 ? 1u<<(sys-1):0;
                e.sv_systems|=bit;
                if ((flags&16) && (sv[15]&1)) e.eph++;
                if ((flags&16) && (sv[15]&2)) e.alm++;
                e.sv_flags|=flags;
                e.cn_valid+=(flags&128)!=0;
                if ((flags&8) && p1_loc_u32(sv+11)==2) e.search++;
                if ((flags&8) && p1_loc_u32(sv+11)==3) { e.tracking++;e.track_systems|=bit; }
                if ((flags&128) && cn && cn<0x7f800000u) e.signal++;
            }
        } else if (e.message==P1_LOC_MEAS) {
            /* Qualcomm v02 mandatory sequence and constellation. Read only
             * aggregate acquisition indicators. Never retain times or IDs. */
            if (t==1 || t==2) {
                if (len!=1) return false;
                if (t==1) e.part=p[0]; else e.parts=p[0];
            } else if (t==3) {
                if (len!=4) return false;
                e.constellation=p1_loc_u32(p);
            } else if (t==0x10) {
                e.clocks=len!=0;
            } else if (t==0x1e) {
                if (len!=8) return false;
                e.has_signal_type=true;e.signal_type=p1_loc_u64(p);
            } else if (t==0x43) {
                if (len!=4) return false;
                e.has_agc_state=true;e.agc_state=p1_loc_u32(p);
            } else if (t==0x1f) {
                if (len!=8) return false;
                e.metrics=1;
                e.agc100=(int32_t)p1_loc_u32(p);e.bp100=(int32_t)p1_loc_u32(p+4);
            } else if (t==0x1b || t==0x2e) {
                /* QMI IDL 66 contains a 25-byte time/speed subrecord (65).
                 * The 64-bit status masks begin at byte 11, then 19. */
                if (!len || p[0]>(t==0x1b?16u:8u) || len!=1u+90u*p[0]) return false;
                e.observations+=p[0];
                for (unsigned i=0;i<p[0];i++) {
                    const uint8_t *sv=p+1+90*i;
                    uint64_t valid=p1_loc_u64(sv+11),status=p1_loc_u64(sv+19);
                    if (status&0xffc0000000000000ull) { e.excluded++; continue; }
                    unsigned cn=p1_loc_u16(sv+27);
                    e.tracking_meas+=p1_loc_u32(sv+3)==3;
                    e.fresh+=(valid&status&0x08000000ull)!=0;
                    e.code+=(valid&status&1)!=0;
                    e.ms_known+=(valid&status&4)!=0;
                    e.edge+=(valid&status&8)!=0;
                    if (cn) e.meas_signal++;
                    if (cn>e.cn10) e.cn10=cn;
                }
            }
        } else if (e.message==P1_LOC_POS) {
            switch(t) {
                case 1: if (len!=4) return false; e.has_status=true;e.status=p1_loc_u32(p);break;
                case 2: if (len!=1) return false; e.has_session=true;e.session=p[0];break;
                case 0x10: if (len!=8) return false; e.lat=p1_loc_u64(p);break;
                case 0x11: if (len!=8) return false; e.lon=p1_loc_u64(p);break;
                case 0x12: if (len!=4) return false; e.accuracy=p1_loc_u32(p);break;
                case 0x23: if (len!=4) return false; e.tech=p1_loc_u32(p);break;
                case 0x25: if (len!=8) return false; e.utc=p1_loc_u64(p);break;
                case 0x2c: case 0x36:
                    if (!len || p[0]>(t==0x2c?80u:176u) || len!=1u+2u*p[0]) return false;
                    if (t==0x36 || !e.used) e.used=p[0];
                    break;
                default: break;
            }
        }
    }
    if (e.kind==2) {
        if (!(seen[0]&4) || !e.tx) return false;
    } else if (e.message==P1_LOC_POS) {
        if (!e.has_status || !e.has_session || e.session!=P1_LOC_SESSION) return false;
        e.coords=(seen[0]&0x30000)==0x30000 &&
            (e.lat&0x7fffffffffffffffull)<=0x4056800000000000ull &&
            (e.lon&0x7fffffffffffffffull)<=0x4066800000000000ull;
        e.valid=!e.status && e.coords && e.accuracy>=0x00800000u && e.accuracy<0x7f800000u &&
            e.utc && (e.tech&1) && !(e.tech&0x830) && e.used>0;
    } else if (e.message==P1_LOC_MEAS) {
        if ((seen[0]&14)!=14 || !e.parts || e.part>e.parts) return false;
    } else if (e.message==P1_LOC_ENGINE) {
        if (e.engine!=1 && e.engine!=2) return false;
    } else if (e.message==P1_LOC_SV) {
        /* Empty sky can omit the optional list. Distinguish missing from zero. */
        if (!e.listed && !(seen[0]&2)) return false;
    } else if (e.message==P1_LOC_GET_LOCK || e.message==P1_LOC_GET_MODE) {
        if (!e.has_status || (!e.status && !e.has_value)) return false;
    } else if (p1_loc_readonly(e.message) || e.message==P1_LOC_XTRA || e.message==P1_LOC_REPORTS || e.message==P1_LOC_MODE || e.message==P1_LOC_TIME) {
        if (!e.has_status) return false;
    } else if (e.message==P1_LOC_NMEA) {
        if (!(seen[0]&2) || !sentences || !p1_nmea_batch(sentences,sentence_bytes,&e.epoch)) return false;
    } else return false;
    *out=e;return true;
}
#endif
