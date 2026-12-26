/* SPDX-License-Identifier: MIT
 * P1 EAGL copy-backed texture validation. The caller holds a read lock.
 * Hash the active rectangle only, including a short final row. A change
 * token is a cache hint; never use this non-cryptographic sum for trust.
 */
#ifndef P1_GL_SPAN_H
#define P1_GL_SPAN_H
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>

struct p1_gl_span { const uint8_t *base; size_t stride,active,rows; };

static inline bool p1_gl_span(const void *start,size_t allocation,const void *data,size_t stride,
    size_t w,size_t h,size_t pixel,struct p1_gl_span *out) {
    if(!out || !start || !data || !stride || !w || !h || !pixel || w>stride/pixel ||
       (uintptr_t)data<(uintptr_t)start || allocation>UINTPTR_MAX-(uintptr_t)start)return false;
    const size_t offset=(uintptr_t)data-(uintptr_t)start;
    if(offset>=allocation || h-1>(allocation-offset)/stride ||
       w*pixel>allocation-offset-(h-1)*stride)return false;
    *out=(struct p1_gl_span){data,stride,w*pixel,h};return true;
}

/* Keep independent lanes for 64-byte groups. Loads use memcpy so unaligned
 * planes and shortened rows never lead to out-of-bounds vector accesses. */
typedef uint32_t p1_gl_u4 __attribute__((ext_vector_type(4)));
static inline p1_gl_u4 p1_gl_block(p1_gl_u4 acc,const uint8_t *src) {
    p1_gl_u4 block;memcpy(&block,src,sizeof block);
    return (acc^block)*16777619u;
}
static inline uint64_t p1_gl_hash(const struct p1_gl_span *span) {
    p1_gl_u4 a={1,2,3,4},b={5,6,7,8},c={9,10,11,12},d={13,14,15,16};
    uint64_t tail=span->active^((uint64_t)span->rows<<32);
    for(size_t row=0;row<span->rows;row++) {
        const uint8_t *p=span->base+row*span->stride;
        size_t bytes=span->active;
        while(bytes>=64) {
            a=p1_gl_block(a,p);b=p1_gl_block(b,p+16);
            c=p1_gl_block(c,p+32);d=p1_gl_block(d,p+48);
            p+=64;bytes-=64;
        }
        while(bytes>=16){a=p1_gl_block(a,p);p+=16;bytes-=16;}
        if(bytes>=8) {
            uint64_t word;memcpy(&word,p,8);
            tail=(tail^word)*0x9e3779b97f4a7c15ull;
            p+=8;bytes-=8;
        }
        for(size_t k=0;k<bytes;k++)tail=(tail^p[k])*0x100000001b3ull;
    }
    const p1_gl_u4 lanes[]={a,b,c,d};
    for(unsigned i=0;i<4;i++)for(unsigned k=0;k<4;k++) {
        tail=(tail^lanes[i][k])*0x9e3779b97f4a7c15ull;
        tail^=tail>>29;
    }
    return tail;
}
#endif
