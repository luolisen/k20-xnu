/* Raphael /soc/qcom,ssc@5c00000 supplies. Obtain the ARC indices from
 * this boot's cmd-db. Keep votes already held on the common XO. Only
 * the two island requests owned here are restored, after PAS shutdown. */
struct p1_slpi_rail {
    uint32_t address, before, target, levels, level;
    bool raised;
};
static struct p1_slpi_rail p1_island[2];
static bool p1_island_active;
static bool
p1_slpi_arc_read(const struct p1_slpi_rail *rail,uint32_t *index)
{
    uint32_t raw;
    if (!raphael_rpmh_read_locked(rail->address,&raw) ||
        (raw&~0x8000000fu) || (raw&15)>=rail->levels) return false;
    *index=raw&15;
    return true;
}
static bool
p1_slpi_arc_prepare(const char *name,struct p1_slpi_rail *rail)
{
    const struct cmd_db_entry *entry=rpmh_resource(name,0);
    unsigned selected=16,count=0;
    uint16_t levels[16]={0};
    /* DT 385 includes RPMH_REGULATOR_LEVEL_OFFSET (1). The ARC table does not. */
    if (!raphael_camera_arc_level(entry,384,&selected,&count,levels) ||
        !entry || !entry->address || selected>=count || !selected || count>16 ||
        levels[selected]!=384) return false;
    *rail=(struct p1_slpi_rail){entry->address,0,selected,count,levels[selected],false};
    if (!p1_slpi_arc_read(rail,&rail->before)) return false;
    if (rail->before>rail->target) rail->target=rail->before;
    rail->level=levels[rail->target];
    return true;
}
static bool
p1_slpi_restore_locked(void)
{
    bool release=true;
    /* Balance CX before MX. Never lower someone else's subsequent vote. */
    for (unsigned i=0;i<2;i++) {
        struct p1_slpi_rail *r=p1_island+i;
        uint32_t current=0;
        if (!r->raised) continue;
        if (!p1_slpi_arc_read(r,&current)) {release=false;break;}
        if (current!=r->before && (current!=r->target ||
            !raphael_rpmh_write_locked(r->address,r->before) ||
            !p1_slpi_arc_read(r,&current) || current!=r->before)) {release=false;break;}
        r->raised=false;
    }
    p1_island_active=!release;
    return release;
}
bool
hakios_raphael_slpi_proxy(bool on)
{
    if (!hakios_is_raphael()) return false;
    lck_mtx_lock(&rpmh_lock);
    bool ok=false;
    if (!on) {ok=p1_slpi_restore_locked();goto done;}
    if (p1_island_active || raphael_rpmh_faulted || !rsc.base) goto done;
    const struct cmd_db_entry *xo=rpmh_resource("xo.lvl",0);
    uint32_t raw=0;
    if (!xo || ((xo->address>>16)&15)!=3 || (xo->address&15) ||
        !raphael_rpmh_read_locked(xo->address,&raw) || (raw&~0x80000000u)!=3 ||
        !p1_slpi_arc_prepare("lcx.lvl",p1_island) ||
        !p1_slpi_arc_prepare("lmx.lvl",p1_island+1) ||
        p1_island[0].address==p1_island[1].address ||
        p1_island[0].address==xo->address || p1_island[1].address==xo->address) goto done;
    tell("P1island: xo=3 cx=%u/%u/%u mx=%u/%u/%u\n",p1_island[0].before,p1_island[0].target,
        p1_island[0].level,p1_island[1].before,p1_island[1].target,p1_island[1].level);
    p1_island_active=true;
    for (unsigned n=0;n<2;n++) {
        struct p1_slpi_rail *r=p1_island+(1-n);
        if (r->target==r->before) continue;
        r->raised=true;
        if (!raphael_rpmh_write_locked(r->address,r->target) ||
            !p1_slpi_arc_read(r,&raw) || raw!=r->target) {
            (void)p1_slpi_restore_locked();goto done;
        }
    }
    ok=true;
done:
    tell("P1island: on=%u ok=%u held=%u changed=%u/%u\n",(unsigned)on,(unsigned)ok,
        (unsigned)p1_island_active,(unsigned)p1_island[0].raised,(unsigned)p1_island[1].raised);
    lck_mtx_unlock(&rpmh_lock);
    return ok;
}
