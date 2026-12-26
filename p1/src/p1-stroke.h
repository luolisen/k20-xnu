/* Bounded diagnostic stroke in the first part of the calibrated segment.
 * Use a fresh baseline, not the factory endpoint, for the return decision.
 * These are software rejection limits in Q10 table coordinates and ms.
 * Timer and GPIO cutoffs operate independently of the position estimator. */
#ifndef P1_STROKE_H
#define P1_STROKE_H
enum p1_trip {
    P1_OK, P1_NO_DATA, P1_INTERVAL, P1_FIELD, P1_REVERSE, P1_LIMIT,
    P1_STALLED, P1_NOT_HOME, P1_WATCH, P1_GATE, P1_UNSTABLE, P1_POWER,
    P1_CANCELLED, P1_INVALID_STATE
};
enum p1_phase { P1_REST, P1_RISE, P1_COAST, P1_FALL, P1_VERIFY, P1_DONE };
struct p1_pilot {
    uint64_t last;
    enum p1_phase phase;
    enum p1_trip trip;
    unsigned samples,prev,low,high,sum,base,away,back,peak;
    bool rise,fall,closed;
};
static bool
p1_trip_set(struct p1_pilot *s,enum p1_trip why)
{
    if (!s->trip) s->trip=why;
    return false;
}
static bool
p1_pilot_next(struct p1_pilot *s,enum p1_phase phase)
{
    if (s->trip || s->phase==P1_DONE || phase!=s->phase+1)
        return p1_trip_set(s,P1_INVALID_STATE);
    s->phase=phase;s->samples=0;s->sum=0;s->low=~0u;s->high=0;
    return true;
}
static bool
p1_pilot_feed(struct p1_pilot *s,const struct p1_location *p,uint64_t now,bool *stop)
{
    *stop=true;
    if (s->trip || s->phase>=P1_DONE || s->samples>=8)
        return p1_trip_set(s,P1_INVALID_STATE);
    if (!p) return p1_trip_set(s,P1_NO_DATA);
    if (s->last && (now<=s->last || now-s->last>16 || now-s->last<5))
        return p1_trip_set(s,P1_INTERVAL);
    if (!now || !p->home || p->top || p->nearest>1 || p->q10>1024)
        return p1_trip_set(s,P1_FIELD);
    unsigned q=p->q10;
    if (s->phase!=P1_REST) {
        if (q+24<s->base || q>s->base+144) return p1_trip_set(s,P1_LIMIT);
        if ((s->phase==P1_RISE && q+16<s->high) ||
            (s->phase==P1_FALL && (q>s->away+16 || (s->samples && q>s->low+16))))
            return p1_trip_set(s,P1_REVERSE);
    }
    s->last=now;s->prev=q;
    if (!s->samples || q<s->low) s->low=q;
    if (q>s->high) s->high=q;
    s->sum+=q;s->samples++;
    if (s->phase==P1_RISE || s->phase==P1_FALL) {
        bool up=s->phase==P1_RISE;
        if (up && q>s->peak) s->peak=q;
        /* Four fresh frames at the measured 100 Hz. Never request fast PWM.
         * End immediately on reaching the soft travel limit in either direction. */
        if (s->samples<4 && (up?q<s->base+64:q>s->base+6)) {
            *stop=false;return true;
        }
        return p1_pilot_next(s,up?P1_COAST:P1_VERIFY);
    }
    if (s->samples<8) return true;
    if (s->high-s->low>20) return p1_trip_set(s,P1_UNSTABLE);
    unsigned mean=(s->sum+4)/8;
    if (s->phase==P1_REST) {
        if (s->low==s->high || mean<256 || mean>768) return p1_trip_set(s,P1_UNSTABLE);
        s->peak=s->base=mean;
        return p1_pilot_next(s,P1_RISE);
    }
    if (s->phase==P1_COAST) {
        s->away=mean;
        /* No direction inference from a current-induced field change alone. */
        if (mean+12<s->base) return p1_trip_set(s,P1_REVERSE);
        if (mean<=s->base+12) return p1_trip_set(s,P1_STALLED);
        return p1_pilot_next(s,P1_FALL);
    }
    s->back=mean;
    if (mean>s->base+12 || mean+12<s->base || s->away<=mean+8)
        return p1_trip_set(s,P1_NOT_HOME);
    s->closed=true;
    return p1_pilot_next(s,P1_DONE);
}
#endif
