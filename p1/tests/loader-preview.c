#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <assert.h>
#include "p1-preview.inc"
int main(void) {
    uint32_t *src=malloc(1080*2340*4),*dst=malloc(270*585*4);
    assert(src && dst);
    for(unsigned i=0;i<1080*2340;i++)src[i]=i;
    assert(p1_preview(dst,src)==270*585*4);
    for(unsigned y=0;y<585;y++)for(unsigned x=0;x<270;x++)
        assert(dst[y*270+x]==(4*y+2)*1080+4*x+2);
    free(dst);free(src);
    puts("all 157950 preview samples in 1080x2340 front buffer verified");
}
