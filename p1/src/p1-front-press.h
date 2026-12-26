/* Xiaomi mi.motor.daemon data_process_func, trigger branch 0x58e4..0x5998.
 * The last calibration row is a separate trigger, not the parked survey.
 * Integer samples and the verified integral factory entries have exact f32
 * differences. Never evaluate during rise, lowering or after disarming. */
#ifndef P1_FRONT_PRESS_H
#define P1_FRONT_PRESS_H
struct p1_press_cal { int16_t top[3],trigger[3]; };
static inline bool
p1_press_read(struct p1_press_cal *out,const struct p1_curve *curve,
              const uint8_t *raw,uint64_t size)
{
    /* Private RPPRES01 + all ten bound factory triples + trigger + CRC32.
     * Do not include the observation in row 10 as a factory trigger. */
    if (!out || !curve || !curve->gap2 || !raw || size!=78 ||
        memcmp(raw,"RPPRES01",8)) return false;
    uint32_t crc=~0u;
    for (unsigned i=0;i<74;i++) {
        crc^=raw[i];
        for (unsigned j=0;j<8;j++) crc=(crc>>1)^((0u-(crc&1u))&0xedb88320u);
    }
    for (unsigned j=0;j<4;j++) if (raw[74+j]!=(uint8_t)(~crc>>(8*j))) return false;
    struct p1_press_cal result={0};
    for (unsigned i=0;i<11;i++) for (unsigned k=0;k<3;k++) {
        const uint8_t *p=raw+8+i*6+k*2;
        int16_t x=(int16_t)((uint16_t)p[0]|((uint16_t)p[1]<<8));
        if (i<10 && x!=curve->row[i][k])return false;
        if (i==9)result.top[k]=x;
        if (i==10)result.trigger[k]=x;
    }
    if (!p1_distance2(result.trigger,result.top) || !p1_distance2(result.trigger,curve->row[10]))return false;
    *out=result;
    return true;
}
static inline unsigned p1_press_delta(int16_t a,int16_t b)
{
    return (unsigned)(a>=b?(int)a-b:(int)b-a);
}
static inline bool
p1_press_match(const struct p1_press_cal *c,const int16_t v[3],bool armed)
{
    return armed &&
        p1_press_delta(v[0],c->top[0])<p1_press_delta(c->trigger[0],c->top[0])+200u &&
        p1_press_delta(v[1],c->top[1])<p1_press_delta(c->trigger[1],c->top[1])+500u &&
        p1_press_delta(v[2],c->top[2])>p1_press_delta(c->trigger[2],c->top[2])+500u;
}
#endif
