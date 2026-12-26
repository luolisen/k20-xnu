/* Travel supervision uses this phone's three-axis factory trajectory and a
 * freshly verified rest vector. Coordinates are table intervals in Q10,
 * never mm. Pure integer code; no hardware writes or storage access. */
#ifndef P1_TRAVEL_H
#define P1_TRAVEL_H
enum p1_travel_fault {
    P1_T_OK, P1_T_SETUP, P1_T_GATES, P1_T_POWER, P1_T_STEP, P1_T_SENSOR,
    P1_T_TIMING, P1_T_FIELD, P1_T_DIRECTION, P1_T_STALL, P1_T_LIMIT,
    P1_T_TIMEOUT, P1_T_CANCEL, P1_T_RELEASE, P1_T_ENDPOINT
};
struct p1_travel_policy {
    bool down,settled_limit;
    unsigned n,prev,best,mark,progress_us,last_us,high_start,brake_us,end_us;
    enum p1_travel_fault fault;
};
struct p1_travel_position {
    unsigned q,nearest;
    bool bottom,top;
};
static bool
p1_travel_fail(struct p1_travel_policy *s,enum p1_travel_fault code)
{
    if (!s->fault) s->fault=code;
    return false;
}
static unsigned
p1_travel_abs(int x)
{
    return x<0?(unsigned)-x:(unsigned)x;
}
static bool
p1_travel_point(const struct p1_curve *c,const int16_t parked[3],const int16_t v[3],
                struct p1_travel_position *result)
{
    if (!c->gap2 || !(v[0] || v[1] || v[2])) return false;
    int16_t corrected[3];
    for (unsigned k=0;k<3;k++) {
        int x=(int)v[k]-parked[k]+c->row[0][k];
        if (x<-32768 || x>32767) return false;
        corrected[k]=(int16_t)x;
    }
    struct p1_location p={0};
    if (!p1_locate(c,corrected,&p)) return false;
    result->q=p.q10;
    result->nearest=p.nearest;
    /* OEM position(0) compares the difference from the stationary vector.
     * The endpoint helper's permissive Y-only fallback is never sufficient. */
    bool near=true;
    for (unsigned k=0;k<3;k++) if (p1_travel_abs((int)v[k]-parked[k])>=510) near=false;
    result->bottom=near && v[2]<0 && p.nearest==0 && p.q10<224 &&
        p1_distance2(v,parked)*16<c->gap2;
    /* The daemon passes position 9 to the top function, which reads row 8.
     * Require its primary branch, positive Z and the final table segment. */
    result->top=v[2]>0 && p.nearest>=8 && p.q10>=8192 &&
        p1_travel_abs((int)v[0]-c->row[8][0])<3000 &&
        p1_travel_abs((int)v[1]-c->row[8][1])<6000 &&
        p1_travel_abs((int)v[2]-c->row[8][2])<3000;
    return true;
}
/* The field on the return leg is not the rise field plus a constant.
 * At the bottom use the factory segments in their original coordinates.
 * Re-zero the one-dimensional position, never translate a whole segment
 * in three dimensions. A permissive "bottom" hit alone is not a stop. */
static bool
p1_return_point(const struct p1_curve *c,const int16_t parked[3],const int16_t v[3],
                struct p1_travel_position *out)
{
    struct p1_location raw={0},zero={0};
    if (v[2]<0 && p1_locate(c,v,&raw) && raw.q10<=2048 &&
        p1_locate(c,parked,&zero) && zero.nearest==0) {
        bool measured=true,factory=true;
        for (unsigned k=0;k<3;k++) {
            if (p1_travel_abs((int)v[k]-parked[k])>=510) measured=false;
            if (p1_travel_abs((int)v[k]-c->row[0][k])>=510) factory=false;
        }
        *out=(struct p1_travel_position){
            .q=raw.q10>zero.q10 ? raw.q10-zero.q10 : 0,
            .nearest=raw.nearest,
            .bottom=raw.nearest==0 && (measured || factory)
        };
        return true;
    }
    return p1_travel_point(c,parked,v,out);
}
/* Trial 143 sits inside the first factory segment above 1, well outside
 * both witnessed and factory zero. Admit the interrupted return only here. */
static bool
p1_return_origin(const struct p1_curve *c,const int16_t v[3])
{
    struct p1_location p={0};
    return v[2]<0 && p1_locate(c,v,&p) && p.nearest==1 &&
        p.q10>=1024 && p.q10<1536 && 4*p.error2<c->gap2 &&
        p1_distance2(v,c->row[10])>c->gap2;
}
static void
p1_travel_policy_init(struct p1_travel_policy *s,bool down,unsigned initial)
{
    *s=(struct p1_travel_policy){
        .down=down,.best=initial,.prev=initial,.mark=initial,
        .high_start=50000,.brake_us=down?775000u:770000u,.end_us=down?825000u:820000u
    };
}
static bool
p1_travel_feed(struct p1_travel_policy *s,const struct p1_travel_position *p,unsigned us)
{
    if (s->fault) return false;
    if (!p || p->q>9216 || p->nearest>9 || (p->bottom && p->top))
        return p1_travel_fail(s,P1_T_FIELD);
    if (!us || us>s->end_us || us<s->last_us || us-s->last_us>18000 ||
        (s->n && us-s->last_us<4500) || s->n>=96)
        return p1_travel_fail(s,P1_T_TIMING);
    unsigned q=p->q;
    /* A change of more than a whole calibration interval in one conversion,
     * or a sustained reversal, invalidates this direction. */
    if (p1_travel_abs((int)q-(int)s->prev)>1024) return p1_travel_fail(s,P1_T_LIMIT);
    if (s->down?q>s->best+144:q+144<s->best) return p1_travel_fail(s,P1_T_DIRECTION);
    if (s->down?q<s->best:q>s->best) s->best=q;
    if (s->down?q+32<=s->mark:q>=s->mark+32) {s->mark=q;s->progress_us=us;}
    /* Allow the complete low-speed launch ramp. The high-speed interval
     * must make forward progress, and may approach an endpoint early. */
    unsigned since=s->progress_us>s->high_start?s->progress_us:s->high_start;
    if (us>=since+30000 && us<s->brake_us && (s->down?p->bottom:p->top))
        s->settled_limit=true;
    if (us>=since+45000 && us<s->brake_us && !s->settled_limit)
        return p1_travel_fail(s,P1_T_STALL);
    s->n++;s->last_us=us;s->prev=q;
    return true;
}
#endif
