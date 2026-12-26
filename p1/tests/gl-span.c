#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "gl-span.h"
int main(void) {
    struct p1_gl_span s;
    unsigned char bytes[64]={0};
    assert(!p1_gl_span(bytes,64,bytes+1,8,8,8,1,&s));
    assert(!p1_gl_span(bytes,64,bytes+1,8,SIZE_MAX,8,2,&s));
    assert(!p1_gl_span(bytes,64,bytes+1,8,1,SIZE_MAX,1,&s));
    assert(!p1_gl_span(bytes,64,bytes+1,8,1,1,0,&s));
    assert(!p1_gl_span(bytes,64,bytes+1,8,1,0,1,&s));
    assert(!p1_gl_span(bytes,64,bytes+1,0,1,1,1,&s));
    assert(!p1_gl_span(bytes+1,63,bytes,8,1,1,1,&s));
    assert(!p1_gl_span(bytes,SIZE_MAX,bytes,8,1,1,1,&s));
    assert(!p1_gl_span(bytes,64,bytes,8,1,1,1,NULL));
    assert(p1_gl_span(bytes,64,bytes+1,8,7,8,1,&s));
    unsigned probes=0;
    for(unsigned w=1;w<144;w++)for(unsigned pixel=1;pixel<=4;pixel++) {
        const size_t pitch=((w*pixel+63)/64)*64,h=3,off=3,sz=off+pitch*(h-1)+w*pixel;
        unsigned char *b=malloc(sz);
        for(unsigned i=0;i<sz;i++)b[i]=(unsigned char)(i*57);
        assert(p1_gl_span(b,sz,b+off,pitch,w,h,pixel,&s));
        assert(!p1_gl_span(b,sz-1,b+off,pitch,w,h,pixel,&s));
        const uint64_t ref=p1_gl_hash(&s);
        for(size_t i=0;i<sz;i++) {
            b[i]^=0x80;
            bool active=i>=off && (i-off)%pitch<w*pixel;
            assert((ref!=p1_gl_hash(&s))==active);
            b[i]^=0x80;probes++;
        }
        free(b);
    }
    printf("GL span: %u active-byte and padding perturbations passed\n",probes);
}
