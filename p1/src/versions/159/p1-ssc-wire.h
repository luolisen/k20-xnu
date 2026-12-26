/* SSC control and reports on the Raphael sensor DSP. Wire layout checked
 * against vayu_ssc.c e7065ca6, libssc's proto2 messages and the QMI Control
 * framing used by that port. All callers use one QRTR port per query. */
#ifndef P1_SSC_WIRE_H
#define P1_SSC_WIRE_H
enum { P1_SSC_REG, P1_SSC_ACCEL, P1_SSC_GYRO, P1_SSC_MAG,
       P1_SSC_LIGHT, P1_SSC_PROX, P1_SSC_TEMP, P1_SSC_GCAL, P1_SSC_MCAL,
       P1_SSC_GEOMAG, P1_SSC_GAME, P1_SSC_ORIENT, P1_SSC_TYPES };
static const char *const p1_ssc_names[P1_SSC_TYPES]={
    "registry","accel","gyro","mag","ambient_light","proximity","sensor_temperature","gyro_cal","mag_cal",
    "geomag_rv","game_rv","device_orient"
};
#define P1_SSC_UID_HALF 0xababababababababull
#define P1_SSC_ASK 512u
#define P1_SSC_ENABLE 513u
#define P1_SSC_CHANGE 514u
#define P1_SSC_DISABLE 10u
struct p1_uid {uint64_t lo,hi;};
static bool p1_uid_same(struct p1_uid a,struct p1_uid b) {return a.lo==b.lo && a.hi==b.hi;}
static const struct p1_uid p1_suid={P1_SSC_UID_HALF,P1_SSC_UID_HALF};
static uint16_t p1_s16(const uint8_t *p) {return (uint16_t)(p[0]|p[1]<<8);}
static uint32_t p1_s32(const uint8_t *p) {return p1_s16(p)|(uint32_t)p1_s16(p+2)<<16;}
static uint64_t p1_s64(const uint8_t *p) {return p1_s32(p)|(uint64_t)p1_s32(p+4)<<32;}
static void p1_sle(uint8_t *p,uint64_t v,unsigned n) {
    for (unsigned i=0;i<n;i++) {p[i]=(uint8_t)v;v>>=8;}
}
/* QMI TLV lengths are little endian. Every protobuf submessage this
 * narrow encoder produces fits in a one-byte varint. No runtime strings. */
static unsigned
p1_ssc_encode(uint8_t *dst,unsigned cap,uint16_t txn,unsigned type,uint32_t msg,struct p1_uid uid)
{
    if (!dst || !txn || type>=P1_SSC_TYPES || cap<96) return 0;
    uint8_t leaf[32]={0};unsigned n=0;
    if (msg==P1_SSC_ASK) {
        if (!p1_uid_same(uid,p1_suid)) return 0;
        const char *name=p1_ssc_names[type];
        unsigned size=(unsigned)strlen(name);
        if (!size || size>sizeof(leaf)-6) return 0;
        leaf[0]=10;leaf[1]=(uint8_t)size;memcpy(leaf+2,name,size);
        n=size+2;
        leaf[n++]=16;leaf[n++]=1; /* updates */
        leaf[n++]=24;leaf[n++]=0; /* all matches */
    } else {
        if (!(uid.lo|uid.hi) || p1_uid_same(uid,p1_suid) ||
            type==P1_SSC_REG || type==P1_SSC_TEMP) return 0;
        if (msg==P1_SSC_CHANGE) {
            if (type<=P1_SSC_MAG || type==P1_SSC_GEOMAG || type==P1_SSC_GAME) return 0;
        } else if (msg==P1_SSC_ENABLE) {
            if (type>P1_SSC_LIGHT && type!=P1_SSC_GEOMAG && type!=P1_SSC_GAME) return 0;
            leaf[0]=13;
            p1_sle(leaf+1,type>=P1_SSC_MAG?0x41200000u:0x42480000u,4); /* 10 / 50 Hz */
            n=5;
        } else if (msg!=P1_SSC_DISABLE) return 0;
    }
    uint8_t *p=dst+12;
    *p++=10;*p++=18;*p++=9;p1_sle(p,uid.lo,8);p+=8;
    *p++=17;p1_sle(p,uid.hi,8);p+=8;
    *p++=21;p1_sle(p,msg,4);p+=4;
    const uint8_t cfg[]={26,4,8,1,16,0,34};
    memcpy(p,cfg,sizeof(cfg));p+=sizeof(cfg);
    *p++=(uint8_t)(n?n+2:0);
    if (n) {*p++=18;*p++=(uint8_t)n;memcpy(p,leaf,n);p+=n;}
    unsigned body=(unsigned)(p-dst)-12;
    *p++=16;*p++=1;*p++=0;*p++=1; /* large report */
    unsigned bytes=(unsigned)(p-dst);
    dst[0]=0;p1_sle(dst+1,txn,2);p1_sle(dst+3,0x20,2);p1_sle(dst+5,bytes-7,2);
    dst[7]=1;p1_sle(dst+8,body+2,2);p1_sle(dst+10,body,2);
    return bytes;
}
struct p1_pb {const uint8_t *p;unsigned n;};
struct p1_field {unsigned id,wire;uint64_t val;struct p1_pb bytes;};
static bool
p1_pb_var(struct p1_pb *b,uint64_t *out)
{
    uint64_t value=0;
    for (unsigned shift=0;shift<64 && b->n;shift+=7) {
        unsigned v=*b->p++;b->n--;
        if (shift==63 && v>1) return false;
        value|=(uint64_t)(v&127)<<shift;
        if (!(v&128)) {*out=value;return true;}
    }
    return false;
}
static bool
p1_pb_field(struct p1_pb *b,struct p1_field *f)
{
    uint64_t key,n;
    if (!p1_pb_var(b,&key) || key>0xffffffffu || !(key>>3)) return false;
    *f=(struct p1_field){.id=(unsigned)(key>>3),.wire=(unsigned)(key&7)};
    switch (f->wire) {
        case 0:return p1_pb_var(b,&f->val);
        case 1:n=8;break;
        case 2:if (!p1_pb_var(b,&n)) return false;break;
        case 5:n=4;break;
        default:return false;
    }
    if (n>b->n) return false;
    f->bytes=(struct p1_pb){b->p,(unsigned)n};
    if (f->wire==1) f->val=p1_s64(b->p);
    if (f->wire==5) f->val=p1_s32(b->p);
    b->p+=n;b->n-=(unsigned)n;return true;
}
static bool
p1_uid_decode(struct p1_pb b,struct p1_uid *out)
{
    struct p1_uid uid={0};unsigned have=0;
    while (b.n) {
        struct p1_field f;
        if (!p1_pb_field(&b,&f)) return false;
        if (f.id>2) continue;
        if (f.wire!=1 || (have&f.id)) return false;
        have|=f.id;
        if (f.id==1) uid.lo=f.val;else uid.hi=f.val;
    }
    if (have!=3 || !(uid.lo|uid.hi)) return false;
    *out=uid;return true;
}
struct p1_ssc_packet {
    bool reply,has_client;
    uint16_t txn,result,error;
    uint64_t client;
    struct p1_pb body;
};
static bool
p1_ssc_envelope(const uint8_t *p,unsigned n,struct p1_ssc_packet *out)
{
    if (!p || !out || n<7 || n>17408 || p1_s16(p+5)!=n-7) return false;
    struct p1_ssc_packet q={.reply=p[0]==2,.txn=p1_s16(p+1)};
    unsigned msg=p1_s16(p+3);
    if (q.reply ? (msg!=0x20 || !q.txn) : (p[0]!=4 || (msg!=0x21 && msg!=0x22))) return false;
    bool data=false;
    p+=7;n-=7;
    while (n) {
        if (n<3) return false;
        unsigned tag=p[0],len=p1_s16(p+1);n-=3;p+=3;
        if (len>n) return false;
        if (tag==2) {
            if (data) return false;
            data=true;
            if (q.reply) {
                if (len!=4) return false;
                q.result=p1_s16(p);q.error=p1_s16(p+2);
            } else {
                if (len<=2 || p1_s16(p)!=len-2) return false;
                q.body=(struct p1_pb){p+2,len-2};
            }
        } else if (tag==(q.reply?16u:1u)) {
            if (q.has_client || (len!=4 && len!=8)) return false;
            q.has_client=true;
            q.client=len==4?p1_s32(p):p1_s64(p);
        }
        p+=len;n-=len;
    }
    if (!data || (!q.reply && !q.has_client)) return false;
    *out=q;return true;
}
struct p1_ssc_hit {
    bool named;
    unsigned total;
    struct p1_uid first;
};
static bool
p1_ssc_hits(struct p1_pb b,unsigned type,struct p1_ssc_hit *out)
{
    if (type>=P1_SSC_TYPES) return false;
    struct p1_ssc_hit h={0};
    while (b.n) {
        struct p1_field f;
        if (!p1_pb_field(&b,&f)) return false;
        if (f.id==1) {
            unsigned n=(unsigned)strlen(p1_ssc_names[type]);
            if (h.named || f.wire!=2 || f.bytes.n!=n || memcmp(f.bytes.p,p1_ssc_names[type],n)) return false;
            h.named=true;
        } else if (f.id==2) {
            struct p1_uid id;
            if (f.wire!=2 || !p1_uid_decode(f.bytes,&id) || p1_uid_same(id,p1_suid) || h.total>=32) return false;
            if (!h.total++) h.first=id;
        }
    }
    *out=h;return true;
}
/* Convert IEEE binary32 to thousandths, using neither an FP register nor
 * an implementation-defined signed shift. Reject invalid/overflow values. */
static bool
p1_ssc_milli(uint32_t u,int32_t *out)
{
    unsigned exp=(u>>23)&255;
    if (exp==255 || exp>148) return false;
    if (exp<116) {*out=0;return true;}
    uint64_t v=((uint64_t)(u&0x7fffff)|0x800000u)*1000;
    unsigned shift=150-exp;
    v=(v+(1ull<<(shift-1)))>>shift;
    if (v>0x7fffffffu) return false;
    *out=(u>>31)?-(int32_t)v:(int32_t)v;
    return true;
}
#include "p1-motion-report.h"
struct p1_ssc_observation {
    struct p1_ssc_hit hit;
    unsigned reports,named,configs,samples,changes,other;
    uint64_t first_ts,last_ts;
    int32_t last[3],min[3],max[3];
    unsigned bins[5],quality,factory;
    uint32_t bits[4];
    unsigned width_min,width_max,rate,dri,present,trusted,initial_unreliable;
    int32_t valid_min[3],valid_max[3];
    struct p1_motion_cal cal;
};
static bool
p1_ssc_body(struct p1_pb b,unsigned type,bool query,struct p1_ssc_observation *o,unsigned *failure)
{
    bool id=false,time=false,body=false;
    uint32_t message=0;uint64_t stamp=0;
    struct p1_pb inner={0};
    while (b.n) {
        struct p1_field f;
        if (!p1_pb_field(&b,&f)) return false;
        if (f.id==1) {
            if (id || f.wire!=5) return false;
            id=true;message=(uint32_t)f.val;
        } else if (f.id==2) {
            if (time || f.wire!=1) return false;
            time=true;stamp=f.val;
        } else if (f.id==3) {
            if (body || f.wire!=2) return false;
            body=true;inner=f.bytes;
        }
    }
    if (!id || !message) return false;
    if (query && message==768) {
        struct p1_ssc_hit h;
        if (!body || !p1_ssc_hits(inner,type,&h)) return false;
        o->hit=h;o->reports++;o->named+=h.named;
    } else if (!query && message==768) {
        if (type>=1 && type<=P1_SSC_PROX && body && !p1_ssc_config(inner,&o->rate,&o->dri,&o->present)) return false;
        o->configs++;
    }
    else if (!query && message==1022) {
        if (type==P1_SSC_GCAL || type==P1_SSC_MCAL) {
            if (!body || !p1_ssc_calibration(inner,stamp,&o->cal)) return false;
        } else o->factory++;
    } else if (!query && ((message==1025 && (type<=P1_SSC_LIGHT || type==P1_SSC_GEOMAG || type==P1_SSC_GAME)) ||
                           (message==769 && type==P1_SSC_PROX) || (message==776 && type==P1_SSC_ORIENT))) {
        int32_t xyz[3]={0};uint32_t bits[4]={0};unsigned quality,width;
        if (!stamp || stamp<=o->last_ts) {*failure=2;return false;}
        if (!body || !p1_ssc_reading(inner,type,xyz,bits,&quality,&width)) {*failure=3;return false;}
        if (!o->samples || width<o->width_min) o->width_min=width;
        if (width>o->width_max) o->width_max=width;
        if (!quality && !o->trusted) o->initial_unreliable++;
        if (quality>0 && quality<=3) {
            for (unsigned i=0;i<3;i++) {
                if (!o->trusted || xyz[i]<o->valid_min[i]) o->valid_min[i]=xyz[i];
                if (!o->trusted || xyz[i]>o->valid_max[i]) o->valid_max[i]=xyz[i];
            }
            o->trusted++;
        }
        o->quality=quality;o->bins[quality]++;memcpy(o->bits,bits,sizeof(bits));
        if (!o->samples) o->first_ts=stamp;
        else if (memcmp(xyz,o->last,sizeof(xyz))) o->changes++;
        for (unsigned i=0;i<3;i++) {
            if (!o->samples || xyz[i]<o->min[i]) o->min[i]=xyz[i];
            if (!o->samples || xyz[i]>o->max[i]) o->max[i]=xyz[i];
            o->last[i]=xyz[i];
        }
        o->samples++;o->last_ts=stamp;
    } else o->other++;
    return true;
}
static bool
p1_ssc_report(struct p1_pb b,unsigned type,struct p1_uid expected,struct p1_ssc_observation *stats,unsigned *failure)
{
    *failure=1;
    struct p1_ssc_observation temp=*stats;
    bool uid=false;unsigned bodies=0;
    while (b.n) {
        struct p1_field f;
        if (!p1_pb_field(&b,&f)) return false;
        if (f.id==1) {
            struct p1_uid actual;
            if (uid || f.wire!=2 || !p1_uid_decode(f.bytes,&actual) || !p1_uid_same(actual,expected)) return false;
            uid=true;
        } else if (f.id==2) {
            if (f.wire!=2 || ++bodies>256 ||
                !p1_ssc_body(f.bytes,type,p1_uid_same(expected,p1_suid),&temp,failure)) return false;
        }
    }
    if (!uid || !bodies) return false;
    *stats=temp;return true;
}
#endif
