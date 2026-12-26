/* The APFS volume is a regular Android file. Recreate this read-only map
 * from the phone on every launch and reject moved or invalid content. */
struct p1_map {
    uint8_t magic[8];
    uint32_t version, count;
    uint64_t start, end, bytes;
    uint8_t type[16], unique[16];
    uint32_t crc, reserved;
};
struct p1_extent { uint32_t first, blocks; };
_Static_assert(sizeof(struct p1_map)==80 && sizeof(struct p1_extent)==8,"P1 map ABI");

static int
p1_map_ok(const struct p1_map *m, uint32_t length, uint64_t capacity)
{
    if (!m || length<sizeof(*m)+12 || memcmp(m->magic,"K20SYS01",8) ||
        m->version!=1 || m->reserved || !m->count || m->count>1024 ||
        length!=sizeof(*m)+m->count*sizeof(struct p1_extent)+4 ||
        !m->start || m->end<m->start || m->end>=0x100000000ULL ||
        !m->bytes || m->bytes>0xffffffffULL || (m->bytes&4095) || m->bytes>capacity) return 0;
    const struct p1_extent *e=(const struct p1_extent *)(m+1);
    uint32_t expected;
    memcpy(&expected,(const uint8_t *)m+length-4,4);
    if (ufs_crc32((const uint8_t *)m,length-4)!=expected) return 0;
    uint64_t blocks=0;
    for (uint32_t i=0;i<m->count;i++) {
        uint64_t lo=e[i].first, hi=lo+e[i].blocks;
        if (!lo || !e[i].blocks || hi>m->end-m->start+1) return 0;
        for (uint32_t j=0;j<i;j++)
            if (hi>e[j].first && lo<(uint64_t)e[j].first+e[j].blocks) return 0;
        blocks+=e[i].blocks;
        if (blocks>m->bytes/4096) return 0;
    }
    return blocks==m->bytes/4096;
}
