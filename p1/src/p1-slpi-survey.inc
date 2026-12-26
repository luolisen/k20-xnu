/* Level 1 inspects only metadata. Level 2 uses the same validated layout
 * for a signed SLPI start. Level 3 adds scoped sensor queries and sampling.
 * Level 4 connects a single isolated FastRPC listener without file access.
 * Level 5 serves the factory sensor registry from a private RAM volume.
 * Level 6 runs the motion, calibration and light/proximity clients together.
 * Level 7 adds two firmware rotation vectors and device orientation.
 * Level 8 additionally admits Compass to the read-only motion snapshot.
 * Level 9 runs this workload alongside an independently linked audio DSP.
 * Level 10 keeps the same hardware profile alive until a host stop.
 * Level 11 uses that service with the verified store AV profile.
 * Level 12 adds a passive, on-demand ERM sink and external ALS client. */
#include "p1-slpi-image.h"
struct p1_slpi_view {
    uint32_t bytes,space,line,entries,found[5],addr[5],start;
};
static uint32_t
p1_slpi_mode(void)
{
    uint32_t mode=0;
    return PE_parse_boot_argn("p1_slpi",&mode,sizeof(mode)) && (mode>=1 && mode<=12)?mode:0;
}
static bool
p1_slpi_allowed(void)
{
    uint32_t v=0;
    static const struct {const char *name; uint32_t val;} need[]={
        {"ufs",2},{"ufs_write",0},{"modem",0},{"p1_rmtfs",1},
        {"wifi",1},{"wifi_file",0},{"ipa_preboot",2},{"cpus",7},{"cpufreq",3},{"power_policy",1},{"chg",0}
    };
    const char *const isolated[]={"p1_av","p1_slim","p1_bus","p1_md","var_hfs","cam","btr"};
    const char *const other[]={"p1_join","p1_nfc",
        "touch_lat","touch_exit","loader_return_after","cam_front_motor","cam_hall","mic",
        "adsp_step","p1_cut","p1_rf","p1_gsi","p1_wan","ufs_native","rec_secs","p1_hobs","p1_cycle"};
    if(!p1_slpi_mode() || !hakios_is_raphael() || pe_arm_get_soc_base_phys()!=HAKIOS_SOC_BASE)return false;
    const bool paired=p1_slpi_mode()>=9;
    if (!PE_parse_boot_argn("adsp",&v,sizeof(v)) || v!=(paired?1u:0u)) return false;
    static const struct {const char *name; uint32_t val;} audio[]={
        {"sound",4},{"sound_below",240},{"sound_gain",0}
    };
    for (unsigned i=0;i<sizeof(audio)/sizeof(*audio);i++) {
        bool present=PE_parse_boot_argn(audio[i].name,&v,sizeof(v));
        if (present!=paired || (present && v!=audio[i].val)) return false;
    }
    for(unsigned i=0;i<sizeof(need)/sizeof(*need);i++)
        if(!PE_parse_boot_argn(need[i].name,&v,sizeof(v)) || v!=need[i].val)return false;
    for(unsigned i=0;i<sizeof(other)/sizeof(*other);i++)
        if(PE_parse_boot_argn(other[i],&v,sizeof(v)))return false;
    if (p1_slpi_mode()>=11) {
        if (p1_slpi_mode()==12 && (PE_parse_boot_argn("haptic",&v,sizeof(v)) ||
            PE_parse_boot_argn("torch",&v,sizeof(v)) || PE_parse_boot_argn("p1_gnss",&v,sizeof(v)) ||
            PE_parse_boot_argn("p1_meas",&v,sizeof(v)) || PE_parse_boot_argn("p1_xtra",&v,sizeof(v)))) return false;
        extern bool hakios_raphael_store_av(void);
        return PE_parse_boot_argn("btr",&v,sizeof(v)) && v==9 && hakios_raphael_store_av();
    }
    for(unsigned i=0;i<sizeof(isolated)/sizeof(*isolated);i++)
        if(PE_parse_boot_argn(isolated[i],&v,sizeof(v)))return false;
    return true;
}
static bool
p1_slpi_record(struct p1_slpi_view *d,const struct smem_entry *e,uint32_t where)
{
    static const uint16_t items[]={P1_SLPI_IN,P1_SLPI_OUT,478,479,480};
    if(e->canary!=SMEM_CANARY || e->padding_data>=e->size || ++d->entries>4096)return false;
    for(unsigned i=0;i<5;i++) {
        if(items[i]!=e->item)continue;
        if(d->found[i])return false;
        d->found[i]=e->size-e->padding_data;
        d->addr[i]=where;
    }
    return true;
}
static bool
p1_slpi_directory(struct p1_slpi_view *v)
{
    struct smem_partition h,again;
    struct smem_entry e;
    struct p1_slpi_view d={0};
    *v=d;
    uint32_t start=smem_partition(SMEM_US,P1_SLPI_HOST,&d.line,&d.bytes);
    if(!start || d.bytes<sizeof(h) || d.bytes>SMEM_SIZE-4096 || start>SMEM_SIZE-4096-d.bytes ||
       !smem_peek(start,&h,sizeof(h)) || memcmp(h.magic,"$PRT",4) || h.size!=d.bytes ||
       !((h.host0==SMEM_US && h.host1==P1_SLPI_HOST) || (h.host1==SMEM_US && h.host0==P1_SLPI_HOST)) ||
       h.free_uncached<sizeof(h) || h.free_uncached>h.free_cached || h.free_cached>h.size)return false;
    d.start=start;
    d.space=h.free_cached-h.free_uncached;
    uint32_t at=sizeof(h);
    while(at<h.free_uncached) {
        uint32_t left=h.free_uncached-at;
        if(left<sizeof(e) || !smem_peek(start+at,&e,sizeof(e)) ||
           e.padding_header>left-sizeof(e) || e.size>left-sizeof(e)-e.padding_header ||
           !p1_slpi_record(&d,&e,start+at+(uint32_t)sizeof(e)+e.padding_header))return false;
        at+=(uint32_t)sizeof(e)+e.padding_header+e.size;
    }
    if(h.free_cached<h.size) {
        if(!d.line || (d.line&(d.line-1)) || d.line>d.bytes)return false;
        uint32_t stride=((uint32_t)sizeof(e)+d.line-1)&~(d.line-1);
        at=h.size;
        while(at>h.free_cached) {
            if(at-h.free_cached<stride)return false;
            at-=stride;
            if(!smem_peek(start+at,&e,sizeof(e)) || e.size>at-h.free_cached ||
               !p1_slpi_record(&d,&e,start+at-e.size))return false;
            at-=e.size;
        }
    }
    if(!smem_peek(start,&again,sizeof(again)) || memcmp(&h,&again,sizeof(h)))return false;
    *v=d;
    return true;
}
#ifndef P1_SLPI_HOST_TEST
#include "p1-slpi-start.inc"
static void
p1_slpi_survey_thread(__unused void *arg,__unused wait_result_t result)
{
    extern bool hakios_wifi_icnss_ready(void);
    for(unsigned i=0;i<600 && !p1_slpi_cancel && (rootvnode==NULLVP || !hakios_wifi_icnss_ready());i++)sleep_ms(100);
    /* Join disk lookup and SMEM inspection too. The lock belongs only to
     * the sensor instance. No GLINK or audio mutex is held while waiting. */
    lck_mtx_lock(&dsp_lock);
    if (p1_slpi_cancel) {
        lck_mtx_unlock(&dsp_lock);
        thread_terminate(current_thread());
        return;
    }
    int disk=-1;
    uint64_t size=0;
    bool ready=rootvnode!=NULLVP && hakios_wifi_icnss_ready() && p1_slpi_allowed();
    const uint8_t *blob=ready?hakios_image_file("fw","slpi-raphael.fw",&size,&disk):NULL;
    struct p1_slpi_image plan={0};
    bool ok=ready && disk==1 && p1_slpi_plan(blob,size,&plan);
    tell("P1slpi: ready=%u disk=%d bytes=%llu image=%u segments=%u payload=%u zero=%u pages=%u\n",
        (unsigned)ready,disk,size,(unsigned)ok,ok?P1_SLPI_COUNT:0,plan.payload,plan.zero_bytes,plan.pages);
    struct p1_slpi_view view={0};
    bool valid=false;
    if(ok) {
        lck_mtx_lock(&hakios_smem_alloc_lock);
        if(!smem)smem=(const volatile uint8_t *)ml_io_map_unmappable(SMEM_PHYS,SMEM_SIZE,VM_WIMG_WCOMB);
        if(smem)valid=p1_slpi_directory(&view);
        if (valid && p1_paired) {
            uint32_t bytes=0,line=0;
            uint32_t start=smem_partition(SMEM_US,SMEM_ADSP,&line,&bytes);
            valid=p1_pair_ready && start && p1_dsp_disjoint(start,bytes,view.start,view.bytes,SMEM_SIZE-4096) &&
                p1_dsp_disjoint(ADSP_MEMORY,ADSP_MEMORY_SIZE,P1_SLPI_BASE,P1_SLPI_LENGTH,0xffffffffu) &&
                PAS_ADSP!=P1_SLPI_PAS && P1_SLPI_HOST!=SMEM_ADSP;
            tell("P1pair: memory=%u audio_bytes=%u sensor_bytes=%u\n",(unsigned)valid,bytes,view.bytes);
        }
        lck_mtx_unlock(&hakios_smem_alloc_lock);
    }
    tell("P1slpi: dir=%u bytes=%u free=%u line=%u entries=%u in=%u out=%u descriptor=%u tx=%u rx=%u writes=0\n",
        (unsigned)valid,view.bytes,view.space,view.line,view.entries,view.found[0],view.found[1],
        view.found[2],view.found[3],view.found[4]);
    if(p1_slpi_mode()>=2) {
        if(p1_sensor_edge && !p1_slpi_cancel && valid && !view.entries && view.bytes==196608 &&
           view.space==196576 && view.line==32) p1_slpi_run(blob,&plan,&view);
        else tell("P1sensor: refused live partition or cancellation\n");
    }
    lck_mtx_unlock(&dsp_lock);
    thread_terminate(current_thread());
}
static void
p1_slpi_survey_start(void)
{
    thread_t t;
    if(!p1_slpi_allowed()) {tell("P1slpi: rejected profile\n");return;}
    if(kernel_thread_start(p1_slpi_survey_thread,NULL,&t)!=KERN_SUCCESS) {
        tell("P1slpi: worker unavailable\n");return;
    }
    thread_deallocate(t);
}
#endif
