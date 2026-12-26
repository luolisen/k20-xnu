/* Refer to bsd/hfs/hfs_format.h, hfs_journal.h and hfs_journal.c.
 * A dirty P1 volume is eligible for XNU's native replay only if it still
 * has our internal 32 MiB HFSJ layout. Never clear the dirty bit here. */
#ifndef P1_GUARDED_FILE
static uint64_t p1_journal_be64(const uint8_t *p) {
    return ((uint64_t)p1_be32(p)<<32) | p1_be32(p+4);
}
static uint32_t p1_journal_sum(const uint8_t *b) {
    uint32_t c=0;
    for(int i=0;i<44;i++)c=(c<<8)^(c+((i>=36 && i<40)?0:b[i]));
    return ~c;
}
/* Returns 1 for a valid empty journal, 2 for a pending transaction. */
static int p1_journal_state(const struct p1_io *io,uint64_t sectors) {
    uint8_t *p=p1_verify_block;
    if(!sectors || sectors>=0x100000000ULL || !io->read(P1_STORE_FIRST,1,p))return 0;
    uint8_t *vh=p+1024;
    if(p1_be32(vh)!=0x48580005 || (p1_be32(vh+4)&0xe180)!=0x2000 ||
       p1_be32(vh+8)!=0x4846534a || p1_be32(vh+40)!=4096 || p1_be32(vh+44)!=sectors)return 0;
    uint32_t jib=p1_be32(vh+12);
    uint8_t uuid[8];memcpy(uuid,vh+104,sizeof(uuid));
    if(!jib || jib>=sectors-1 || !io->read(P1_STORE_FIRST+sectors-1,1,p))return 0;
    vh=p+3072;
    if(p1_be32(vh)!=0x48580005 || (p1_be32(vh+4)&0xe080)!=0x2000 ||
       p1_be32(vh+40)!=4096 || p1_be32(vh+44)!=sectors || p1_be32(vh+12)!=jib ||
       memcmp(vh+104,uuid,sizeof(uuid)))return 0;
    if(!io->read(P1_STORE_FIRST+jib,1,p) || p1_be32(p)!=1)return 0;
    uint64_t off=p1_journal_be64(p+36),len=p1_journal_be64(p+44);
    if(len!=(32ULL<<20) || off!=((uint64_t)jib+1)*4096 || off+len>(sectors-1)*4096)return 0;
    if(!io->read(P1_STORE_FIRST+off/4096,1,p))return 0;
    /* This port writes little-endian journal headers and 4 KiB sectors. */
    uint32_t a[11];uint64_t bounds[3];
    memcpy(a,p,sizeof(a));memcpy(bounds,p+8,sizeof(bounds));
    if(a[0]!=0x4a4e4c78 || a[1]!=0x12345678 || bounds[2]!=len ||
       bounds[0]<4096 || bounds[0]>len || bounds[1]<4096 || bounds[1]>len ||
       ((bounds[0]|bounds[1])&4095) || a[8]<4096 || a[8]>=len || (a[8]&4095) ||
       a[9]!=p1_journal_sum(p) || a[10]!=4096)return 0;
    return bounds[0]==bounds[1]?1:2;
}
#endif
