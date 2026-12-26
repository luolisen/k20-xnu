/* Explicit haptic=6 in disposable mode 10 only. Use exactly the same
 * finite envelope and peak as level 4. Keep the SSC and PMIC locks disjoint. */
#include "p1-erm-imu.h"
static bool
p1_erm_profile(void)
{
    uint32_t stream=0,gnss=0,writes=1;
    return PE_parse_boot_argn("p1_slpi",&stream,sizeof(stream)) && stream==10 &&
        PE_parse_boot_argn("p1_gnss",&gnss,sizeof(gnss)) && gnss==2 &&
        PE_parse_boot_argn("ufs_write",&writes,sizeof(writes)) && writes==0;
}
static void
p1_erm_test(void)
{
    static const unsigned drive[]={0,1,1,0,1,0,0,1,0,1,1,0};
    unsigned complete=0;
    for (unsigned i=0;i<sizeof(drive)/sizeof(drive[0]) && !rh_leaving && !rh_bad;i++) {
        /* Every pair of snapshots overlaps. Use the same cadence when off. */
        struct p1_erm_pair p={0};
        if (!p1_erm_observe(NULL)) break;
        p.start=now_us();
        if (!p1_erm_observe(&p) || rh_leaving || rh_bad || now_us()-p.start>5000) break;
        uint64_t actual=now_us();
        if (drive[i]) {
            if (!rh_start(16384)) break;
            rh_events++;
        }
        wait_ms(60);
        if (rh_leaving) break;
        if (drive[i]) rh_stop();
        uint64_t stop=now_us();
        if (rh_bad || rh_leaving || !p1_erm_observe(&p)) break;
        wait_ms(220);
        if (rh_leaving || !p1_erm_observe(&p)) break;
        wait_ms(260);
        if (rh_leaving || !p1_erm_observe(&p)) break;
        say("P1erm: trial=%u drive=%u begin_us=%llu lag=%u duration=%u\n",i,drive[i],p.start,
            (unsigned)(actual-p.start),(unsigned)(stop-actual));
        for (unsigned j=0;j<2;j++) {
            const struct p1_erm_measure *m=p.axes+j;
            say("P1erm: index=%u axis=%u serial=%u gap=%u bad=%u\n",i,j,m->serial,m->largest_gap,m->bad);
            for (unsigned k=0;k<3;k++) {
                const struct p1_erm_window *w=m->win+k;
                say("P1erm: id=%u sensor=%u phase=%u n=%u sum=%llu peak=%llu at=%d\n",
                    i,j,k,w->count,w->sum,w->peak,w->peak_us);
            }
        }
        complete++;
        if (stop-actual>RH_MAX_US) break;
        if (i+1<sizeof(drive)/sizeof(drive[0])) wait_ms(800+((i*137)%281));
    }
    say("P1erm: complete=%u pulses=%u fault=%u\n",complete,rh_events,(unsigned)rh_bad);
}
