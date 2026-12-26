/* Temporary Tavil probe, with optional time-sharing after rear warmup.
 * This is an AP request to the existing VRM, never a raw PMIC command.
 * The only admissible saved request is 0/0/0. A nonzero value belongs
 * to someone else. No direct control of the shared 1.8 V supply. */
static struct {
    uint32_t address;
    unsigned dirty;
    bool held;
} p1_codec_rail;
static struct {
    uint32_t enable;
    bool owned;
} p1_tavil_ref;

/* Only this RAM profile may issue codec value writes. The existing shared
 * read-only wake profile continues to allow rear warmup. */
static bool
p1_wcd_isolated(void)
{
    uint32_t v=0,mode=0;
    const char *const exclude[]={"mic","cam","cam_session","cam_front_session","cam_hall",
        "cam_front_probe","cam_front_motor","sound","p1_bus","var_hfs","p1_join","loader_return_after"};
    if (!hakios_is_raphael() || !PE_parse_boot_argn("p1_slim",&mode,sizeof(mode)) || (mode!=8 && mode!=9 && mode!=10) ||
        !PE_parse_boot_argn("ufs_write",&v,sizeof(v)) || v ||
        !PE_parse_boot_argn("adsp",&v,sizeof(v)) || v!=1 ||
        !PE_parse_boot_argn("modem",&v,sizeof(v)) || v ||
        !PE_parse_boot_argn("p1_rmtfs",&v,sizeof(v)) || v!=1 ||
        !PE_parse_boot_argn("ipa_preboot",&v,sizeof(v)) || v!=2) return false;
    if (mode==10 && (!PE_parse_boot_argn("sound",&v,sizeof(v)) || v!=4 ||
        !PE_parse_boot_argn("sound_below",&v,sizeof(v)) || v!=240 ||
        !PE_parse_boot_argn("sound_gain",&v,sizeof(v)) || v)) return false;
    for (unsigned i=0;i<sizeof(exclude)/sizeof(exclude[0]);++i) {
        if (mode==10 && !strcmp(exclude[i],"sound")) continue;
        if (PE_parse_boot_argn(exclude[i],&v,sizeof(v))) return false;
    }
    return true;
}

static bool
p1_tavil_ref_read(uint32_t *value)
{
    uint32_t raw=0;
    return p1_tavil_ref.enable && raphael_rpmh_read_locked(p1_tavil_ref.enable,&raw) &&
        raphael_rpmh_decode_vrm(raw,1,value);
}

/* The cmd-db entry, and only its enable request, belong to this transaction.
 * An already asserted AP request must never be withdrawn on our behalf. */
bool hakios_raphael_tavil_clock(bool, unsigned *);
bool
hakios_raphael_tavil_clock(bool acquire, unsigned *dirty)
{
    if (!dirty || !p1_wcd_isolated()) return false;
    uint32_t v=0;
    bool ok=false;
    lck_mtx_lock(&rpmh_lock);
    if (raphael_rpmh_faulted || !p1_codec_rail.held || p1_codec_rail.dirty!=7 ||
        raphael_camera_power.active || !rsc.base) goto done;
    if (!acquire) {
        if (!p1_tavil_ref.owned || !p1_tavil_ref.enable) goto done;
        if (!p1_tavil_ref_read(&v)) goto done;
        if (v && (!raphael_rpmh_write_locked(p1_tavil_ref.enable,0) || !p1_tavil_ref_read(&v) || v)) goto done;
        p1_tavil_ref.owned=false;
        p1_tavil_ref.enable=0;
        ok=true;
        goto done;
    }
    if (p1_tavil_ref.owned || p1_tavil_ref.enable) goto done;
    const struct cmd_db_entry *e=rpmh_resource("lnbclka2",0);
    if (!e || ((e->address>>16)&15u)!=4 || (e->address&255u) || e->address==p1_codec_rail.address) goto done;
    p1_tavil_ref.enable=e->address+4;
    if (!p1_tavil_ref_read(&v) || v) {p1_tavil_ref.enable=0;goto done;}
    p1_tavil_ref.owned=true;
    ok=raphael_rpmh_write_locked(p1_tavil_ref.enable,1) && p1_tavil_ref_read(&v) && v==1;
done:
    *dirty=p1_tavil_ref.owned;
    lck_mtx_unlock(&rpmh_lock);
    return ok;
}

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
        !PE_parse_boot_argn("p1_slim",&mode,sizeof(mode)) || (mode!=7 && ((mode!=8 && mode!=9 && mode!=10) || !p1_wcd_isolated())) ||
        !PE_parse_boot_argn("ufs_write",&value,sizeof(value)) || value ||
        (PE_parse_boot_argn("cam",&cam,sizeof(cam)) &&
            (cam!=5 || !PE_parse_boot_argn("cam_session",&session,sizeof(session)) || session!=1)) ||
        PE_parse_boot_argn("mic",&value,sizeof(value))) return false;
    bool ok=false;
    lck_mtx_lock(&rpmh_lock);
    if (raphael_rpmh_faulted || raphael_camera_power.active || p1_tavil_ref.owned) goto done;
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
