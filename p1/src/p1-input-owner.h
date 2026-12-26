/* Called under touch_lock. In a guarded RAM run, a physical contact or
 * hardware button ends scripted control for this boot. Release any synthetic
 * fingers before posting the first device event, including a same-ID down. */
struct p1_input_owner {
    int state; /* -1 normal, 0 unattended diagnostic, 1 hardware has taken over */
    unsigned down;
    struct { uint32_t x,y; } last[2];
};
typedef void (*p1_input_emit)(uint32_t,uint32_t,uint32_t,uint32_t);
static int
p1_input_route(struct p1_input_owner *s, bool hardware, uint32_t kind,
    uint32_t finger, uint32_t x, uint32_t y, p1_input_emit emit)
{
    if (s->state >= 0) {
        if (hardware && !s->state) {
            s->state=1;
            for (unsigned i=0; i<2; i++) {
                if (s->down & (1u<<i))
                    emit(HAKIOS_TOUCH_UP,i,s->last[i].x,s->last[i].y);
            }
            s->down=0;
        } else if (!hardware) {
            if (s->state) return ECANCELED;
            if (finger>=2 || kind<HAKIOS_TOUCH_DOWN || kind>HAKIOS_TOUCH_UP) return EINVAL;
            unsigned bit=1u<<finger;
            if (((s->down & bit)!=0)==(kind==HAKIOS_TOUCH_DOWN)) return EINVAL;
            s->last[finger].x=x; s->last[finger].y=y;
            if (kind==HAKIOS_TOUCH_UP) s->down&=~bit;
            else s->down|=bit;
        }
    }
    emit(kind,finger,x,y);
    return 0;
}
