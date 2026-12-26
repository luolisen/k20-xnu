/* Temporary Tavil probe, with optional time-sharing after rear warmup.
 * This is an AP request to the existing VRM, never a raw PMIC command.
 * The only admissible saved request is 0/0/0. A nonzero value belongs
 * to someone else. No direct control of the shared 1.8 V supply. */
static struct {
    uint32_t address;
    unsigned dirty, owners;
    bool held, retiring;
} p1_codec_rail;
static struct {
    uint32_t enable;
    bool owned;
} p1_tavil_ref;

/* Shared BOB is limited to the rear camera + handset microphone.
 * Profile 1 is the instrumented RAM experiment. Profile 2 uses the same
 * physical paths with the RAM HFSX candidate or the verified local slot.
 * Neither profile changes ownership of an existing firmware request. */
enum {P1_BOB_CAM=1, P1_BOB_MIC=2};
static bool
p1_av_profile(void)
{
    uint32_t mode=0,v=0;
    if (!hakios_is_raphael() || !PE_parse_boot_argn("p1_slim",&v,sizeof(v)) || v!=10 ||
        !PE_parse_boot_argn("p1_av",&mode,sizeof(mode)) || (mode!=1 && mode!=2)) return false;
    static const struct { const char *key; uint32_t expected; } req[]={
        {"cam",5},{"cam_session",1},{"cam_af",3},{"cam_warmup",4},{"ufs_write",0},
        {"adsp",1},{"modem",0},{"p1_rmtfs",1},{"ipa_preboot",2},
        {"sound",4},{"sound_below",240},{"sound_gain",0}
    };
    for (unsigned i=0;i<sizeof(req)/sizeof(req[0]);++i)
        if (!PE_parse_boot_argn(req[i].key,&v,sizeof(v)) || v!=req[i].expected) return false;
    const char *const exclude[]={"mic","cam_hall","cam_front_probe","cam_front_motor",
        "p1_join","loader_return_after","p1_cycle","p1_retract","p1_from_top","p1_hobs"};
    for (unsigned i=0;i<sizeof(exclude)/sizeof(exclude[0]);++i)
        if (PE_parse_boot_argn(exclude[i],&v,sizeof(v))) return false;
    const char *const diagnostic[]={"cam_front_session","p1_ui_guard","p1_camdiag"};
    for (unsigned i=0;i<sizeof(diagnostic)/sizeof(diagnostic[0]);++i) {
        bool present=PE_parse_boot_argn(diagnostic[i],&v,sizeof(v));
        if (mode==1 ? (!present || v!=1) : present) return false;
    }
    if (mode==1)
        return !PE_parse_boot_argn("p1_bus",&v,sizeof(v)) && !PE_parse_boot_argn("var_hfs",&v,sizeof(v));
    const char *const debug[]={"touch_lat","touch_exit","cam_front_shot","p1_cut","p1_gsi",
        "p1_wan","ufs_native","rec_secs","p1_rf","p1_nfc"};
    for (unsigned i=0;i<sizeof(debug)/sizeof(debug[0]);++i)
        if (PE_parse_boot_argn(debug[i],&v,sizeof(v))) return false;
    uint32_t bus=0,md=0;
    if (!PE_parse_boot_argn("p1_bus",&bus,sizeof(bus)) ||
        !PE_parse_boot_argn("p1_md",&md,sizeof(md)) ||
        !PE_parse_boot_argn("ufs",&v,sizeof(v)) || v!=2 ||
        !PE_parse_boot_argn("wifi",&v,sizeof(v)) || v!=1) return false;
    if (bus==2 && md==1)
        return PE_parse_boot_argn("p1_inline",&v,sizeof(v)) && v==1 &&
            PE_parse_boot_argn("p1_gen",&v,sizeof(v)) && v==0;
    return bus==3 && !md && !PE_parse_boot_argn("p1_inline",&v,sizeof(v)) &&
        !PE_parse_boot_argn("p1_gen",&v,sizeof(v));
}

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
    if (mode==10 && PE_parse_boot_argn("p1_av",&v,sizeof(v))) return p1_av_profile();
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
        !rsc.base || (p1_av_profile() ? !(p1_codec_rail.owners&P1_BOB_MIC) :
        raphael_camera_power.active)) goto done;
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
    if (p1_av_profile()) return !raphael_rpmh_faulted && !p1_codec_rail.retiring &&
        !(p1_codec_rail.owners&P1_BOB_CAM) && (!p1_codec_rail.dirty ||
        (p1_codec_rail.held && p1_codec_rail.owners==P1_BOB_MIC && p1_codec_rail.dirty==7));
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

/* rpmh_lock spans admission, all readbacks and the transfer of ownership.
 * 3300 mV is Tavil's request and is inside the FDT camera BOB range.
 * A second consumer never changes a live request. Rollback belongs only
 * to the first writer, even if the controller reports a failed write. */
static bool
p1_bob_matches(unsigned mv, unsigned enable, unsigned mode)
{
    const unsigned expect[]={mv,enable,mode};
    uint32_t v=0;
    for (unsigned i=0;i<3;++i)
        if (!p1_codec_vote_read(i,&v) || v!=expect[i]) return false;
    return true;
}

static bool
p1_bob_update(unsigned owner, bool acquire)
{
    unsigned before=p1_codec_rail.owners, op=0;
    bool ok=false;
    if (raphael_rpmh_faulted || (owner!=P1_BOB_CAM && owner!=P1_BOB_MIC) ||
        (owner==P1_BOB_MIC && p1_tavil_ref.owned)) goto done;
    if (!acquire) {
        if (!(before&owner)) goto done;
        if (before!=owner) {
            op=3;
            p1_codec_rail.owners=before&~owner;
            ok=true;
        } else {
            op=4;
            if (!p1_codec_rail.retiring && !p1_bob_matches(3300,1,2)) goto done;
            p1_codec_rail.retiring=true;
            if (p1_codec_vote_clear()) {
                p1_codec_rail.owners=0;
                p1_codec_rail.retiring=false;
                ok=true;
            }
        }
        goto done;
    }
    if ((before&owner) || p1_codec_rail.retiring) goto done;
    const struct cmd_db_entry *e=rpmh_resource("bobc1",0);
    if (!e || ((e->address>>16)&15u)!=4 || (e->address&255u)) goto done;
    need(&rsc);
    if (!rsc.base) goto done;
    if (before) {
        op=2;
        if (!p1_codec_rail.held || p1_codec_rail.dirty!=7 ||
            e->address!=p1_codec_rail.address || !p1_bob_matches(3300,1,2)) goto done;
        p1_codec_rail.owners|=owner;
        ok=true;
        goto done;
    }
    if (p1_codec_rail.held || p1_codec_rail.dirty) goto done;
    op=1;
    p1_codec_rail.address=e->address;
    if (!p1_bob_matches(0,0,0)) { p1_codec_rail.address=0;goto done; }
    p1_codec_rail.owners=owner;
    if (p1_codec_vote_put(0,3300) && p1_codec_vote_put(2,2) && p1_codec_vote_put(1,1)) {
        p1_codec_rail.held=true;
        ok=true;
    } else {
        p1_codec_rail.retiring=true;
        if (!raphael_rpmh_faulted && p1_codec_vote_clear()) {
            p1_codec_rail.owners=0;
            p1_codec_rail.retiring=false;
        }
    }
done:
    tell("P1bob: owner=%u acquire=%u op=%u before=%u after=%u dirty=%u ok=%u\n",
        owner,(unsigned)acquire,op,before,p1_codec_rail.owners,p1_codec_rail.dirty,(unsigned)ok);
    return ok;
}

static bool
p1_bob_camera_step(bool restore)
{
    if (!raphael_camera_power.active) return false;
    /* Camera unwinds every rail even when its first GPIO step failed. */
    if (restore && !(p1_codec_rail.owners&P1_BOB_CAM)) return true;
    if (!restore && raphael_camera_power.failed) return false;
    bool ok=p1_bob_update(P1_BOB_CAM,!restore);
    if (!ok) raphael_camera_power.failed=true;
    raphael_camera_power.dirty[1]=(p1_codec_rail.owners&P1_BOB_CAM)?p1_codec_rail.dirty:0;
    return ok;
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
    if (mode==10 && p1_av_profile()) {
        ok=p1_bob_update(P1_BOB_MIC,acquire);
        *dirty=(p1_codec_rail.owners&P1_BOB_MIC)?p1_codec_rail.dirty:0;
        lck_mtx_unlock(&rpmh_lock);
        return ok;
    }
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
