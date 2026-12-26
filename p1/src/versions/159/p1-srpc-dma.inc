/* Sensor FastRPC only. This is a separately owned Apps SMMU stage-1
 * translation. Register layout from MiCode arm-smmu-regs.h. The context
 * format is shared with Raphael audio and Wi-Fi, never their page tables. */
#include "p1-srpc-layout.h"
#define P1_SD_PAGE 4096u
#define P1_SD_TABLES (4u*P1_SD_PAGE)
#define P1_SD_PAGES (P1_SRPC_BYTES/P1_SD_PAGE)
#define P1_SD_SMR(i) (0x800u+4u*(i))
#define P1_SD_S2CR(i) (0xc00u+4u*(i))
#define P1_SD_VALID (0x80000000u|P1_SRPC_SID)
#define P1_SD_SCTLR ((1u<<12)|(1u<<8)|(1u<<5)|7u)
#define P1_SD_PTE (3ull|(1ull<<6)|(2ull<<8)|(1ull<<10)|(1ull<<11))
#define P1_SD_FSR 0xc00001feu
struct p1_sd_reg {uint32_t off,old,want,mask,seen;};
struct p1_sd_map {
    vm_offset_t base,tables,data;
    uint32_t cb,context,index,before,after,syndrome;
    uint32_t fsr,where,changed;
    struct p1_sd_reg reg[14];
    bool mapped,dirty,conflict,retained,restored,enabled,quirk,retired,route_ok,tlb_ok;
};
static struct p1_sd_map p1_sd;
static uint32_t p1_sd_read(unsigned off) {return rd(p1_sd.base+off);}
static void p1_sd_write(unsigned off,uint32_t value) {wr(p1_sd.base+off,value);settle();}
static bool p1_sd_addr(uint64_t pa) {return pa && !(pa&4095) && pa<(1ull<<36);}
static bool
p1_sd_tables(void)
{
    /* One root and one child at each lower level. The 64 KiB packet fits
     * entirely within one leaf. No identity or catch-all mapping exists. */
    if (!p1_sd.tables || !p1_sd.data || (p1_sd.tables&4095) || (p1_sd.data&4095) ||
        (P1_SRPC_IOVA&4095) || (P1_SRPC_IOVA>>39) || ((P1_SRPC_IOVA>>12)&511)+P1_SD_PAGES>512) return false;
    uint64_t *a=(uint64_t *)p1_sd.tables,*b=a+512,*c=b+512;
    uint64_t pages[3+P1_SD_PAGES];
    for (unsigned i=0;i<3+P1_SD_PAGES;i++) {
        vm_offset_t va=i<3?p1_sd.tables+i*4096:p1_sd.data+(i-3)*4096;
        uint64_t pa=kvtophys(va);
        if (!p1_sd_addr(pa) || kvtophys(va+4095)!=pa+4095) return false;
        for (unsigned j=0;j<i;j++) if (pages[j]==pa) return false;
        pages[i]=pa;
    }
    memset(a,0,P1_SD_TABLES);
    a[(P1_SRPC_IOVA>>30)&511]=pages[1]|3;
    b[(P1_SRPC_IOVA>>21)&511]=pages[2]|3;
    for (unsigned i=0;i<P1_SD_PAGES;i++) c[((P1_SRPC_IOVA>>12)&511)+i]=pages[3+i]|P1_SD_PTE;
    p1_sd_sync(p1_sd.tables,P1_SD_TABLES);
    p1_sd_sync(p1_sd.data,P1_SRPC_BYTES);
    return true;
}
static bool
p1_sd_tlb(void)
{
    p1_sd_write(p1_sd.cb+0x610,p1_sd.context);
    p1_sd_write(p1_sd.cb+0x610,p1_sd.reg[6].old>>16);
    p1_sd_write(p1_sd.cb+0x7f0,~0u);
    for (unsigned i=0;i<100;i++) {
        if (!(p1_sd_read(p1_sd.cb+0x7f4)&1)) return true;
        sleep_ms(1);
    }
    return false;
}
static bool
p1_sd_pick(void)
{
    bool used[256]={0};
    uint32_t cr=p1_sd_read(0),id=p1_sd_read(0x20),id1=p1_sd_read(0x24),id2=p1_sd_read(0x28);
    unsigned matches=id&255,banks=id1&255,first=(id1>>16)&255;
    unsigned page=(id1>>31)?65536:4096,pages=2u<<((id1>>28)&7);
    p1_sd.where=1;
    if ((cr&9) || (id&0x48000000u)!=0x48000000u || !(id2&0x1000u) ||
        !matches || first>=banks || banks>pages || 2*page*pages!=P1_SRPC_SPAN) return false;
    p1_sd.before=p1_sd_read(0x48);
    p1_sd.where=2;
    unsigned free=matches;
    for (unsigned i=0;i<matches;i++) {
        uint32_t m=p1_sd_read(P1_SD_SMR(i)),r=p1_sd_read(P1_SD_S2CR(i));
        if (m>>31) {
            if (!((P1_SRPC_SID^m)&~(m>>16)&0x7fffu)) return false;
            used[r&255]=true;
        } else if (free==matches) free=i;
    }
    if (free==matches) return false;
    p1_sd.where=3;
    unsigned n=first;
    for (;n<banks;n++) {
        if (used[n]) continue;
        uint32_t cb=page*(pages+n);
        if (!(p1_sd_read(cb)&1) && !(p1_sd_read(cb+0x58)&P1_SD_FSR) && !(p1_sd_read(cb+0x7f4)&1)) break;
    }
    if (n>=banks) return false;
    p1_sd.index=free;p1_sd.context=n;p1_sd.cb=page*(pages+n);
    uint64_t ttbr=kvtophys(p1_sd.tables)|((uint64_t)n<<48);
    uint32_t cb=p1_sd.cb;
    struct p1_sd_reg plan[]={
        {cb,0,0,1,0},
        {page+0x800+4*n,0,1,1,0},
        {page+4*n,0,(1u<<16)|(3u<<8)|(15u<<12),0x30000u,0},
        {cb+0x10,0,1u|(1u<<4)|(7u<<15),7,0},
        {cb+0x30,0,25u|(1u<<8)|(1u<<10)|(3u<<12)|(1u<<23),0x80ff3fu,0},
        {cb+0x20,0,(uint32_t)ttbr,~0u,0},
        {cb+0x24,0,(uint32_t)(ttbr>>32),0x00ff000fu,0},
        {cb+0x28,0,0,~0u,0},{cb+0x2c,0,0,0x00ff000fu,0},
        {cb+0x38,0,0xf404ff44u,~0u,0},{cb+0x3c,0,0,~0u,0},
        {cb,0,P1_SD_SCTLR,1,0},
        {P1_SD_S2CR(free),0,n,0x300ffu,0},
        {P1_SD_SMR(free),0,P1_SD_VALID,0xffff7fffu,0}
    };
    _Static_assert(sizeof(plan)==sizeof(p1_sd.reg),"SMMU journal size");
    memcpy(p1_sd.reg,plan,sizeof(plan));
    for (unsigned i=0;i<14;i++) p1_sd.reg[i].old=p1_sd_read(plan[i].off);
    return !(p1_sd.reg[0].old&1) && !(p1_sd.reg[13].old>>31);
}
/* The SMMU lock protects allocation, publication and teardown. A competing
 * owner, incomplete invalidation or refused restoration pins the buffer. */
static bool
p1_sd_publish(void)
{
    if (!p1_sd_pick()) return false;
#ifdef P1_SENSOR_INSTANCE
    if (p1_paired && (!p1_pair_ready ||
        !p1_dsp_distinct(p1_audio_match,p1_audio_context,p1_sd.index,p1_sd.context) ||
        !p1_dsp_audio_route(p1_audio_match,p1_audio_context,p1_sd_read(P1_SD_SMR(p1_audio_match)),
                            p1_sd_read(P1_SD_S2CR(p1_audio_match))))) return false;
#endif
    for (unsigned i=0;i<14;i++) {
        struct p1_sd_reg *r=&p1_sd.reg[i];
        p1_sd.where=i+4;
        if (i==11 && !p1_sd_tlb()) return false;
        if (i==11) r->old=p1_sd.reg[0].seen;
        if (i==3) r->want=(r->want&0x38017u)|(r->old&~0x38017u);
        if (p1_sd_read(r->off)!=r->old) {p1_sd.conflict=true;return false;}
        p1_sd.dirty=true;p1_sd.changed=i+1;
        p1_sd_write(r->off,r->want);
        r->seen=p1_sd_read(r->off);
        if ((r->seen^r->want)&r->mask) return false;
    }
    p1_sd.enabled=true;p1_sd.where=18;
    return true;
}
static bool
p1_sd_owned(void)
{
    for (unsigned j=0;j<p1_sd.changed;j++) {
        if (!j && p1_sd.changed>=12) continue;
        const struct p1_sd_reg *r=&p1_sd.reg[j];
        if (p1_sd_read(r->off)!=r->seen) return false;
    }
    unsigned matches=p1_sd_read(0x20)&255;
    for (unsigned i=0;i<matches;i++) {
        uint32_t m=p1_sd_read(P1_SD_SMR(i));
        if (!(m>>31) || i==p1_sd.index) continue;
        unsigned route=p1_sd_read(P1_SD_S2CR(i));
        if ((route&0x300ffu)==p1_sd.context || !((P1_SRPC_SID^m)&~(m>>16)&0x7fffu)) return false;
    }
    return true;
}
static bool
p1_sd_check_write(unsigned off,uint32_t value)
{
    p1_sd_write(off,value);
    return p1_sd_read(off)==value;
}
static bool
p1_sd_route_inactive(void)
{
    return !(p1_sd.reg[13].old>>31) && p1_sd_read(p1_sd.reg[13].off)==p1_sd.reg[13].old &&
        p1_sd_read(p1_sd.reg[12].off)==p1_sd.reg[12].old;
}
/* Some mediated context banks do not accept their initial CBAR again.
 * This is a distinct result: an inactive, pointer-free bank is not reported
 * as byte-restored. Same contract as the board's camera IFE driver. */
static bool
p1_sd_retire(void)
{
    uint32_t cb=p1_sd.cb;
    if (!p1_sd.route_ok || !p1_sd_route_inactive() || (p1_sd.reg[0].old&1) ||
        p1_sd.reg[1].old || p1_sd.reg[2].old || p1_sd.reg[12].old!=0x200ffu ||
        !p1_sd_check_write(cb,0) || !p1_sd_check_write(p1_sd.reg[1].off,1) ||
        !p1_sd_check_write(p1_sd.reg[2].off,0x1f300u)) return false;
    for (unsigned i=5;i<=8;i++) if (!p1_sd_check_write(p1_sd.reg[i].off,0)) return false;
    p1_sd.tlb_ok=p1_sd_tlb();
    if (!p1_sd.tlb_ok || p1_sd_read(cb) || (p1_sd_read(cb+0x58)&P1_SD_FSR) ||
        !p1_sd_route_inactive()) return false;
    for (unsigned i=5;i<=8;i++) if (p1_sd_read(p1_sd.reg[i].off)) return false;
    p1_sd.retired=true;
    p1_sd.changed=0;p1_sd.dirty=false;
    return true;
}
static bool
p1_sd_restore(void)
{
    if (!p1_sd.dirty) return true;
    if (!p1_sd_owned()) {p1_sd.conflict=true;return false;}
    p1_sd.fsr=p1_sd_read(p1_sd.cb+0x58);
    p1_sd.after=p1_sd_read(0x48);
    if (p1_sd.after) p1_sd.syndrome=p1_sd_read(0x54)&0xffffu;
    struct p1_sd_reg *r=p1_sd.reg;
    unsigned n=p1_sd.changed;
    if (n>=14 && !p1_sd_check_write(r[13].off,r[13].old)) return false;
    if (r[13].old>>31 || p1_sd_read(r[13].off)!=r[13].old) return false;
    if (n>=13 && !p1_sd_check_write(r[12].off,r[12].old)) {
        /* Linux 7.0.14 qcom_smmu_write_s2cr and Raphael's own validated
         * camera teardown. This encoding only applies AFTER an invalid SMR
         * and an ignored write of the original FAULT route. Never activate
         * a bypass route. Only the exact saved FAULT readback is accepted. */
        if (r[12].old!=0x200ffu || p1_sd_read(r[12].off)!=r[12].seen ||
            p1_sd_read(r[13].off)!=r[13].old || !p1_sd_check_write(r[13].off,r[13].old)) return false;
        p1_sd_write(r[12].off,0x100ffu);
        if (!p1_sd_route_inactive()) return false;
        p1_sd.quirk=true;
    }
    if (!p1_sd_route_inactive()) return false;
    p1_sd.route_ok=true;
    if (!p1_sd_check_write(p1_sd.cb,0)) return false;
    if (p1_sd.fsr&P1_SD_FSR) {
        p1_sd_write(p1_sd.cb+0x58,p1_sd.fsr&P1_SD_FSR);
        if (p1_sd_read(p1_sd.cb+0x58)&P1_SD_FSR) return false;
    }
    if (n>=6) {
        p1_sd.tlb_ok=p1_sd_tlb();
        if (!p1_sd.tlb_ok) return false;
    }
    if (n>=2 && !p1_sd_check_write(r[1].off,r[1].old)) return false;
    if (n>=3 && !p1_sd_check_write(r[2].off,r[2].old)) return p1_sd_retire();
    for (unsigned i=3;i<n && i<11;i++) if (!p1_sd_check_write(r[i].off,r[i].old)) return false;
    if (!p1_sd_check_write(r[0].off,r[0].old) || !p1_sd_route_inactive()) return false;
    for (unsigned i=0;i<n && i<11;i++) if (p1_sd_read(r[i].off)!=r[i].old) return false;
    p1_sd.changed=0;p1_sd.dirty=false;
    return true;
}
