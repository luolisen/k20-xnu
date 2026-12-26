/* Temporary Tavil probe, with optional time-sharing after rear warmup.
 * This is an AP request to the existing VRM, never a raw PMIC command.
 * The only admissible saved request is 0/0/0. A nonzero value belongs
 * to someone else. No direct control of the shared 1.8 V supply. */
static struct {
    uint32_t address;
    unsigned dirty;
    bool held;
} p1_codec_rail;

/* Wait outside the lock. This is only a scheduling hint: admission below
 * always checks the current owner and the saved request under rpmh_lock. */
bool hakios_raphael_tavil_window(unsigned *);
bool
hakios_raphael_tavil_window(unsigned *polls)
{
    if (!polls) return false;
    *polls=0;
    for (;;) {
        lck_mtx_lock(&rpmh_lock);
        bool busy=raphael_camera_power.active;
        bool fault=raphael_rpmh_faulted || p1_codec_rail.held || p1_codec_rail.dirty;
        lck_mtx_unlock(&rpmh_lock);
        if (fault || !busy || *polls>=600) return !fault && !busy;
        sleep_ms(10);
        ++*polls;
    }
}

static bool
p1_camera_wait_for_codec(void)
{
    /* Called with rpmh_lock held, and returns with it held. Never sleep
     * on a failed rollback. In that case both consumers must back off. */
    for (unsigned n=0;n<100 && p1_codec_rail.held && !raphael_rpmh_faulted;++n) {
        lck_mtx_unlock(&rpmh_lock);
        sleep_ms(5);
        lck_mtx_lock(&rpmh_lock);
    }
    return !p1_codec_rail.held && !p1_codec_rail.dirty && !raphael_rpmh_faulted;
}

static bool
p1_codec_vote_read(unsigned i, uint32_t *value)
{
    uint32_t raw=0;
    return i<3 && p1_codec_rail.address &&
        raphael_rpmh_read_locked(p1_codec_rail.address+4*i,&raw) &&
        raphael_rpmh_decode_vrm(raw,i,value);
}

static bool
p1_codec_vote_put(unsigned i, uint32_t value)
{
    uint32_t back=0;
    p1_codec_rail.dirty|=1u<<i;
    return raphael_rpmh_write_locked(p1_codec_rail.address+i*4,value) &&
        p1_codec_vote_read(i,&back) && back==value;
}

static bool
p1_codec_vote_clear(void)
{
    /* A failed command may already have taken effect. Never reduce a
     * voltage with our enable still asserted, even on a failed rollback. */
    const unsigned order[]={1,2,0};
    for (unsigned i=0;i<3;++i) {
        unsigned k=order[i];
        if (!(p1_codec_rail.dirty&(1u<<k))) continue;
        if (!p1_codec_vote_put(k,0)) return false;
        p1_codec_rail.dirty&=~(1u<<k);
    }
    p1_codec_rail.held=false;
    p1_codec_rail.address=0;
    return true;
}

bool hakios_raphael_tavil_vote(bool acquire, unsigned *dirty);
bool
hakios_raphael_tavil_vote(bool acquire, unsigned *dirty)
{
    uint32_t mode=0,value=1,cam=0,session=0;
    if (!dirty || !hakios_is_raphael() ||
        !PE_parse_boot_argn("p1_slim",&mode,sizeof(mode)) || mode!=7 ||
        !PE_parse_boot_argn("ufs_write",&value,sizeof(value)) || value ||
        (PE_parse_boot_argn("cam",&cam,sizeof(cam)) &&
            (cam!=5 || !PE_parse_boot_argn("cam_session",&session,sizeof(session)) || session!=1)) ||
        PE_parse_boot_argn("mic",&value,sizeof(value))) return false;
    bool ok=false;
    lck_mtx_lock(&rpmh_lock);
    if (raphael_rpmh_faulted || raphael_camera_power.active) goto done;
    if (!acquire) {
        if (p1_codec_rail.held || p1_codec_rail.dirty) ok=p1_codec_vote_clear();
        goto done;
    }
    if (p1_codec_rail.held || p1_codec_rail.dirty) goto done;
    const struct cmd_db_entry *e=rpmh_resource("bobc1",0);
    if (!e || ((e->address>>16)&15u)!=4 || (e->address&255u)) goto done;
    need(&rsc);
    if (!rsc.base) goto done;
    p1_codec_rail.address=e->address;
    for (unsigned i=0;i<3;++i) {
        if (!p1_codec_vote_read(i,&value) || value) {
            p1_codec_rail.address=0;
            goto done;
        }
    }
    if (p1_codec_vote_put(0,3300) && p1_codec_vote_put(2,2) && p1_codec_vote_put(1,1)) {
        p1_codec_rail.held=true;
        ok=true;
    } else if (!raphael_rpmh_faulted) {
        (void)p1_codec_vote_clear();
    }
done:
    *dirty=p1_codec_rail.dirty;
    lck_mtx_unlock(&rpmh_lock);
    return ok;
}
