/* One fixed contiguous file on a clean, unmounted filesystem. Unlike
 * ordinary FIEMAP descriptors, these coordinates come only from a second
 * recovery mount with the underlying block device set read-only. */
static int p1_match_disk(uint64_t lba,const uint8_t *want,uint32_t n) {
    if(!p1_media_live() || !n || n>2 || lba>=p1_target.capacity || n>p1_target.capacity-lba)return 0;
    uintptr_t dst=(uintptr_t)p1_verify_block;
    flush_dcache(dst,dst+n*4096);
    if(p1_target.bio->read_blocks(p1_target.bio,p1_target.id,lba,n*4096,p1_verify_block))return 0;
    flush_dcache(dst,dst+n*4096);
    return !memcmp(p1_verify_block,want,n*4096) && p1_media_live();
}
static int p1_media_marked(void) {
    const uint64_t last=p1_file_first+2+(512ULL<<8);
    return p1_media_live() && p1_target.record==p1_file_first && p1_file_first>=p1_main_start &&
        p1_cp_first>1 && p1_cp_first+512<p1_main_start && last+2<=p1_target.capacity-P1_STORE_TRAILER &&
        !memcmp(p1_file_head,"K20FILE1",8) && !memcmp(p1_file_tail,"K20TAIL1",8) &&
        p1_match_disk(p1_cp_first,p1_cp_a,1) && p1_match_disk(p1_cp_first+512,p1_cp_b,1) &&
        p1_match_disk(p1_file_first,p1_file_head,2) && p1_match_disk(last,p1_file_tail,2);
}
static int p1_media_bind(const struct p1_map *m,uint32_t length,const char *args) {
    memset(&p1_target,0,sizeof(p1_target));
    if(!args || !str_eq(args,(const char *)p1_expected_args) || !m || length!=sizeof(p1_expected_map) ||
       memcmp(m,p1_expected_map,length) || !p1_map_ok(m,length,0xffffffffULL))return 0;
    const struct p1_extent *ex=(const struct p1_extent *)(m+1);
    const uint64_t end=p1_file_first+4+(512ULL<<8);
    for(uint32_t i=0;i<m->count;i++){
        if((uint64_t)ex[i].first+ex[i].blocks>p1_file_first && ex[i].first<end)return 0;
    }
    uint64_t cap=m->end-m->start+1;
    if(p1_store_length(cap)!=(512ULL<<8) || cap!=p1_file_capacity)return 0;
    efi_block_io *b=p1_cache_partition(m);
    if(!b || !b->media)return 0;
    p1_target.bio=b;p1_target.media=b->media;p1_target.id=b->media->media_id;
    p1_target.capacity=cap;p1_target.sectors=p1_store_length(cap);p1_target.record=p1_file_first;
    if(!p1_media_marked())return 0;
    /* Reread all 512 MiB and compare with the offline recovery snapshot
     * before publishing any media. No allocation or bounce buffer alias. */
    uint32_t crc=0xffffffffu;
    uintptr_t pa=(uintptr_t)block_buffer;
    for(uint32_t i=0;i<(512u<<8);i+=256) {
        if(!p1_media_live())return 0;
        flush_dcache(pa,pa+(1u<<20));
        if(b->read_blocks(b,p1_target.id,p1_file_first+2+i,1u<<20,block_buffer))return 0;
        flush_dcache(pa,pa+(1u<<20));
        crc=p1_copy_crc((uint64_t *)(block_buffer+(1u<<20)),(const uint64_t *)block_buffer,1u<<20,crc);
        wdt_pet();
    }
    if(~crc!=p1_file_crc || !p1_media_marked())return 0;
    print("P1 file: both checkpoints, both guards and 512 MiB verified, unmounted test only\n");
    return 1;
}
