/* The development loader receives an empty sparse HFSX volume in XNUP.
 * No carrier file, UFS extent, or partition write callback. All pages
 * are held in the reserved 512 MiB RAM backend until orderly return. */
#ifdef P1_UEFI_STORE
#error "The resident store loader must not include the RAM seed loader"
#endif
#define P1_INLINE_MAX_PAGES 4096u
static int
p1_inline_seed(const void *record,uint32_t length,uint64_t address,uint64_t remaining,
    uint64_t capacity,int shadow,int cut)
{
    const uint8_t *p=record;
    if (!p || ((uintptr_t)p&7) || shadow!=1 || cut || !address || (address&4095) ||
        remaining<RESIDENT_RD_RESERVE+P1_LAB_BYTES || address>~0ULL-P1_LAB_BYTES ||
        length<16u+P1_SPARSE_SKIP+8192u+32u || length>48u+P1_SPARSE_SKIP+P1_INLINE_MAX_PAGES*4096u ||
        memcmp(p,"K20INL01",8)) return 0;
    uint32_t bytes=0,crc=0;
    memcpy(&bytes,p+8,4);memcpy(&crc,p+12,4);
    if (bytes!=length-48 || (uintptr_t)p>~(uintptr_t)0-length ||
        ((uintptr_t)p<address+P1_LAB_BYTES && address<(uintptr_t)p+length)) return 0;
    const struct p1_shadow_header *h=(const struct p1_shadow_header *)(p+16);
    if (memcmp(h->magic,"K20SHD01",8) || h->version!=1 || h->used<2 ||
        h->used>P1_INLINE_MAX_PAGES || h->reserved[0] || h->reserved[1] ||
        !h->sectors || h->sectors!=p1_store_length(capacity) ||
        bytes!=P1_SPARSE_SKIP+h->used*4096u || h->lba[0] || h->lba[h->used-1]!=h->sectors-1) return 0;
    /* The fresh input is ordered. It cannot contain duplicate pages or
     * references outside the exact data-region geometry. */
    for(uint32_t i=1;i<h->used;i++) if(h->lba[i]<=h->lba[i-1])return 0;
    for(uint32_t i=32u+4*h->used;i<P1_SPARSE_SKIP;i++)if(p[16+i])return 0;
    const char *key=(const char *)(p+16+bytes);
    for(unsigned i=0;i<32;i++)
        if(!((key[i]>='0' && key[i]<='9') || (key[i]>='a' && key[i]<='f')))return 0;
    if (ufs_crc32(p+16,bytes)!=crc) return 0;
    uint8_t *dst=(uint8_t *)(uintptr_t)address;
    memcpy(dst,p+16,bytes);
    for(uint64_t at=bytes;at<P1_LAB_BYTES;) {
        uint64_t count=P1_LAB_BYTES-at;
        if(count>(16u<<20))count=16u<<20;
        memset(dst+at,0,count);at+=count;wdt_pet();
    }
    if(ufs_crc32(dst,bytes)!=crc)return 0;
    memcpy(p1_return_key,key,32);p1_return_key[32]=0;
    print("P1 lab: inline HFSX seed pages=%d RAM-only, no carrier\n",(uint64_t)h->used);
    return 1;
}
