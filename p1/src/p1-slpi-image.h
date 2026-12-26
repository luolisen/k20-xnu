/* Unmodified Qualcomm MDT followed by the nonempty b02..b20 files, in
 * program-header order. Only offsets into the verified object are returned.
 * CRC detects staging damage. The signed firmware remains intact for PAS. */
#ifndef P1_SLPI_IMAGE_H
#define P1_SLPI_IMAGE_H
#include "p1-slpi-layout.h"
struct p1_slpi_segment {uint32_t pos,offset,bytes,memory;};
struct p1_slpi_image {
    struct p1_slpi_segment seg[P1_SLPI_COUNT];
    uint32_t pages,zero_bytes,payload;
};
static uint32_t
p1_slpi_u32(const uint8_t *p)
{
    return (uint32_t)p[0]|(uint32_t)p[1]<<8|(uint32_t)p[2]<<16|(uint32_t)p[3]<<24;
}
static uint32_t
p1_slpi_crc(const uint8_t *data,uint32_t n)
{
    uint32_t c=~0u;
    while(n--) {
        c^=*data++;
        for(unsigned k=0;k<8;k++)c=(c>>1)^(0xedb88320u & (0u-(c&1u)));
    }
    return ~c;
}
static bool
p1_slpi_plan(const uint8_t *p,uint64_t size,struct p1_slpi_image *out)
{
    if(!out)return false;
    memset(out,0,sizeof(*out));
    if(!p || size!=P1_SLPI_BYTES || memcmp(p,"\177ELF\001\001\001",7) ||
        p1_slpi_u32(p+16)!=0x00a40002u || p1_slpi_u32(p+20)!=1 ||
        p1_slpi_u32(p+24)!=P1_SLPI_LINK || p1_slpi_u32(p+28)!=52 ||
        p1_slpi_u32(p+40)!=(32u<<16|52u) || (p1_slpi_u32(p+44)&65535)!=(P1_SLPI_COUNT+2u))
        return false;
    const uint8_t *a=p+52,*h=a+32;
    if(p1_slpi_u32(a) || p1_slpi_u32(h) || p1_slpi_u32(a+16)!=52+32*(P1_SLPI_COUNT+2) ||
       ((p1_slpi_u32(h+24)>>24)&7)!=2 || p1_slpi_u32(h+16)!=P1_SLPI_MDT-p1_slpi_u32(a+16))
        return false;
    struct p1_slpi_image result={0};
    uint32_t cursor=P1_SLPI_MDT,limit=0;
    for(unsigned i=0;i<P1_SLPI_COUNT;i++) {
        const uint8_t *r=h+32*(i+1);
        uint32_t address=p1_slpi_u32(r+12),file=p1_slpi_u32(r+16);
        uint32_t mem=p1_slpi_u32(r+20),flags=p1_slpi_u32(r+24);
        if(p1_slpi_u32(r)!=1 || !mem || file>mem || !(flags&(1u<<27)) || ((flags>>24)&7)==2 ||
           address<P1_SLPI_LINK || address-P1_SLPI_LINK>=P1_SLPI_LENGTH || (address&3) ||
           (!i && address!=P1_SLPI_LINK) || file>P1_SLPI_BYTES-cursor)return false;
        uint32_t offset=address-P1_SLPI_LINK;
        if(offset<limit || mem>P1_SLPI_LENGTH-offset)return false;
        result.seg[i]=(struct p1_slpi_segment){cursor,offset,file,mem};
        result.zero_bytes+=mem-file;
        cursor+=file;
        limit=offset+mem;
    }
    if(cursor!=P1_SLPI_BYTES || limit!=P1_SLPI_LENGTH ||
       p1_slpi_crc(p,P1_SLPI_MDT)!=P1_SLPI_HEADER_CRC ||
       p1_slpi_crc(p,P1_SLPI_BYTES)!=P1_SLPI_CRC)return false;
    result.payload=cursor-P1_SLPI_MDT;
    result.pages=limit/4096u;
    *out=result;
    return true;
}
#endif
