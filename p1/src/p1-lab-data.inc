/*
 * One explicitly requested test volume. The only path to flash is via a
 * regular file copied by Android. Here the backing media is always read-only.
 * Never allow the new volume to alias the resident APFS or the DT/boot args.
 */
#define P1_LAB_BYTES (512ULL << 20)
static const char *p1_return_data;
static char p1_return_key[33];

static uint32_t
p1_be32(const uint8_t *p)
{
    return ((uint32_t)p[0]<<24) | ((uint32_t)p[1]<<16) | ((uint32_t)p[2]<<8) | p[3];
}

static int
p1_lab_header(const uint8_t *d, uint64_t bytes)
{
    if (!d || bytes!=P1_LAB_BYTES) return 0;
    const uint8_t *h=d+1024,*alt=d+bytes-1024;
    /* HFSX v5, 4 KiB allocation blocks, journaled, clean, not inconsistent. */
    return p1_be32(h)==0x48580005 && (p1_be32(h+4)&0xe100)==0x2100 &&
        p1_be32(h+40)==4096 && p1_be32(h+44)==bytes/4096 &&
        p1_be32(alt)==p1_be32(h) && p1_be32(alt+40)==4096 &&
        p1_be32(alt+44)==bytes/4096;
}

static int
p1_separate(const struct p1_map *system,const struct p1_map *lab)
{
    if (system->start!=lab->start || system->end!=lab->end ||
        memcmp(system->type,lab->type,16) || memcmp(system->unique,lab->unique,16)) return 0;
    const struct p1_extent *a=(const struct p1_extent *)(system+1),*b=(const struct p1_extent *)(lab+1);
    for (uint32_t i=0;i<system->count;i++) for (uint32_t j=0;j<lab->count;j++) {
        if ((uint64_t)a[i].first+a[i].blocks>b[j].first && (uint64_t)b[j].first+b[j].blocks>a[i].first) return 0;
    }
    return 1;
}

static int
p1_load_lab(const struct p1_map *system, const struct p1_map *lab, uint32_t size,
    uint64_t address, uint64_t remaining,int shadow)
{
    if (!system || !lab || size<32 || remaining<RESIDENT_RD_RESERVE+P1_LAB_BYTES ||
        !p1_map_ok(lab,size-32,P1_LAB_BYTES) || lab->bytes!=P1_LAB_BYTES ||
        !p1_separate(system,lab)) return 0;
    const char *key=(const char *)lab+size-32;
    for (int j=0;j<32;j++) if (!((key[j]>='0' && key[j]<='9') || (key[j]>='a' && key[j]<='f'))) return 0;
    uint8_t *dest=(uint8_t *)(uintptr_t)address;
    if (!p1_read_file(lab,dest) || (shadow?memcmp(dest,"K20SHD01",8):!p1_lab_header(dest,lab->bytes))) return 0;
    memcpy(p1_return_key,key,32);
    p1_return_key[32]=0;
    if(shadow)print("P1 lab: sparse carrier validated, RAM only\n");
    else print("P1 lab: validated read-only HFSX input, md2 bytes=%d extents=%d\n",lab->bytes,(uint64_t)lab->count);
    return 1;
}

/* Independently checksum the precise block range after the kernel exits.
 * The receiver also checks the clean header, journal and catalog via fsck_hfs. */
static uint32_t
p1_lab_crc(const uint8_t *d, uint64_t bytes)
{
    uint32_t crc=0xffffffffu;
    for (uint64_t off=0;off<bytes;off+=8) {
        uint64_t word;
        memcpy(&word,d+off,8);
        __asm__ volatile(".arch_extension crc\ncrc32x %w0, %w0, %1" : "+r"(crc):"r"(word));
        if (!(off&0xffffff)) wdt_pet();
    }
    return ~crc;
}
