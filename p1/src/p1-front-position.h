/* Live preview uses the unmodified factory coordinate in both directions.
 * In trial 142 the falling field left the factory tube in segments 6..8.
 * Only there, validate against the separately witnessed stationary offset.
 * Never change coordinate systems mid-flight. */
#ifndef P1_FRONT_POSITION_H
#define P1_FRONT_POSITION_H
static bool
p1_front_near(const int16_t v[3],const int16_t ref[3])
{
    for (unsigned k=0;k<3;k++)
        if (p1_travel_abs((int)v[k]-ref[k])>=510) return false;
    return true;
}
static bool
p1_front_position(const struct p1_curve *c,bool down,const int16_t v[3],
                  struct p1_travel_position *pos)
{
    struct p1_location raw={0};
    if (!p1_project(c,v,&raw)) return false;
    bool primary=raw.error2*16<=c->gap2*9;
    if (!primary) {
        struct p1_travel_position corroborated={0};
        if (!down || raw.q10<6*1024 || raw.q10>=9*1024 ||
            !p1_travel_point(c,c->row[10],v,&corroborated) ||
            p1_travel_abs((int)raw.q10-(int)corroborated.q)>1024) return false;
    }
    /* Use the daemon's full XYZ bottom branch, with the factory nearest
     * point and polarity. The Y-only fallback also accepts a protruding
     * module. Position(0)'s tighter per-axis test is local to one rest. */
    *pos=(struct p1_travel_position){
        .q=raw.q10,.nearest=raw.nearest,
        .bottom=primary && raw.nearest==0 && v[2]<0 &&
            p1_travel_abs((int)v[0]-c->row[0][0])<3000 &&
            p1_travel_abs((int)v[1]-c->row[0][1])<4500 &&
            p1_travel_abs((int)v[2]-c->row[0][2])<3000,
        .top=primary && raw.nearest>=8 && raw.q10>=8192 && v[2]>0 &&
            p1_travel_abs((int)v[0]-c->row[8][0])<3000 &&
            p1_travel_abs((int)v[1]-c->row[8][1])<6000 &&
            p1_travel_abs((int)v[2]-c->row[8][2])<3000
    };
    return true;
}
#endif
