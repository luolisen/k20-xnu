/* Caller has validated the MDT, reserved range and PAS ownership. Copy
 * only PT_LOAD contents, preserving gaps and the sub-word tail of each BSS. */
#ifndef P1_SLPI_MEMORY_H
#define P1_SLPI_MEMORY_H
static bool
p1_slpi_bounds(const struct p1_slpi_image *plan,uint32_t span,uint32_t bytes)
{
    if (!plan || span!=P1_SLPI_LENGTH || bytes!=P1_SLPI_BYTES ||
        plan->pages!=span/4096u) return false;
    uint32_t cursor=P1_SLPI_MDT,end=0,zero=0;
    for (unsigned i=0;i<P1_SLPI_COUNT;i++) {
        const struct p1_slpi_segment *seg=plan->seg+i;
        if ((seg->offset&7) || (!i && seg->offset) || seg->offset<end ||
            seg->offset>=span || !seg->memory || seg->memory>span-seg->offset ||
            seg->pos!=cursor || seg->bytes>bytes-cursor || seg->bytes>seg->memory) return false;
        cursor+=seg->bytes;
        end=seg->offset+seg->memory;
        zero+=seg->memory-seg->bytes;
    }
    return end==span && cursor==bytes && plan->payload==bytes-P1_SLPI_MDT && plan->zero_bytes==zero;
}
static bool
p1_slpi_memory(volatile uint8_t *area,uint32_t span,const uint8_t *blob,uint32_t bytes,
    const struct p1_slpi_image *plan,bool verify)
{
    if (!area || ((uintptr_t)area&7) || !blob || !p1_slpi_bounds(plan,span,bytes)) return false;
    for (unsigned i=0;i<P1_SLPI_COUNT;i++) {
        const struct p1_slpi_segment *seg=plan->seg+i;
        volatile uint8_t *out=area+seg->offset;
        const uint8_t *src=blob+seg->pos;
        uint32_t j=0;
        for (;j+8<=seg->memory;j+=8) {
            uint64_t value=0;
            if (j<seg->bytes) {
                uint32_t left=seg->bytes-j;
                memcpy(&value,src+j,left>=8?8:left);
            }
            volatile uint64_t *dest=(volatile uint64_t *)(out+j);
            if (verify) {if (*dest!=value) return false;}
            else *dest=value;
        }
        for (;j<seg->memory;j++) {
            uint8_t value=j<seg->bytes?src[j]:0;
            if (verify) {if (out[j]!=value) return false;}
            else out[j]=value;
        }
    }
    return true;
}
#endif
