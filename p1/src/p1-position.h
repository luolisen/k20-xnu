/* Unit-specific AKM09970 calibration. Values are signed raw sensor counts.
 * The projected coordinate is in intervals of the OEM table, never in mm.
 * This file contains no motor/power operation, time delay or register access. */
#ifndef P1_POSITION_H
#define P1_POSITION_H
struct p1_curve {
    int16_t row[11][3]; /* 0..9 factory positions, 10 observed parked mean */
    uint64_t gap2;
};
struct p1_location {
    unsigned q10, nearest;
    uint64_t error2;
    bool home, top;
};
static uint64_t
p1_distance2(const int16_t x[3], const int16_t y[3])
{
    uint64_t d=0;
    for (unsigned k=0;k<3;k++) {
        int64_t a=(int64_t)x[k]-y[k];
        d+=(uint64_t)(a*a);
    }
    return d;
}
static bool
p1_curve_read(struct p1_curve *c,const uint8_t *data,uint64_t size)
{
    if (!data || size!=78 || memcmp(data,"RPHALL01",8)) return false;
    uint32_t crc=~0u;
    for (unsigned i=0;i<74;i++) {
        crc^=data[i];
        for (unsigned j=0;j<8;j++) crc=(crc>>1) ^ ((0u-(crc&1u))&0xedb88320u);
    }
    for (unsigned j=0;j<4;j++) if (data[74+j]!=(uint8_t)(~crc>>(8*j))) return false;
    c->gap2=~(uint64_t)0;
    for (unsigned i=0;i<11;i++) {
        for (unsigned k=0;k<3;k++) {
            const uint8_t *p=data+8+6*i+2*k;
            c->row[i][k]=(int16_t)((uint16_t)p[0] | ((uint16_t)p[1]<<8));
        }
        if (!c->row[i][0] && !c->row[i][1] && !c->row[i][2]) return false;
        for (unsigned j=0;j<i && i<10;j++) {
            uint64_t d=p1_distance2(c->row[i],c->row[j]);
            if (!d) return false;
            if (d<c->gap2) c->gap2=d;
        }
    }
    if (c->row[9][2]<=0 || c->row[10][2]>=0 ||
        16*p1_distance2(c->row[10],c->row[0])>=9*c->gap2) return false;
    for (unsigned j=2;j<10;j++) if (p1_distance2(c->row[10],c->row[j])<=c->gap2) return false;
    return true;
}
/* Reject fields outside a tube around the measured segments. All intermediate
 * products fit in int64_t even for saturated, mutually opposite axes. */
static bool
p1_project(const struct p1_curve *c,const int16_t axes[3],struct p1_location *loc)
{
    if (!c->gap2 || (!axes[0] && !axes[1] && !axes[2])) return false;
    uint64_t closest=~(uint64_t)0;
    *loc=(struct p1_location){.error2=~(uint64_t)0};
    for (unsigned i=0;i<10;i++) {
        const int16_t *a=c->row[i];
        uint64_t d=p1_distance2(axes,a);
        if (d<closest) {closest=d;loc->nearest=i;}
        if (i==9) break;
        const int16_t *b=c->row[i+1];
        int64_t den=(int64_t)p1_distance2(a,b),dot=0;
        if (!den) return false;
        for (unsigned k=0;k<3;k++) dot+=((int64_t)axes[k]-a[k])*(b[k]-a[k]);
        int64_t t=dot<=0?0:dot>=den?1024:(dot*1024+den/2)/den;
        uint64_t err=0;
        for (unsigned k=0;k<3;k++) {
            int64_t e=((int64_t)axes[k]-a[k])*1024-(b[k]-a[k])*t;
            err+=(uint64_t)(e*e);
        }
        err=(err+524288)/1048576;
        if (err<loc->error2) {loc->error2=err;loc->q10=i*1024+(unsigned)t;}
    }
    loc->home=loc->nearest<=1 && axes[2]<0 && 16*p1_distance2(axes,c->row[10])<c->gap2;
    loc->top=loc->nearest==9 && axes[2]>0 && 16*p1_distance2(axes,c->row[9])<9*c->gap2;
    return true;
}
static bool
p1_locate(const struct p1_curve *c,const int16_t axes[3],struct p1_location *loc)
{
    return p1_project(c,axes,loc) && loc->error2*16<=c->gap2*9;
}
#endif
