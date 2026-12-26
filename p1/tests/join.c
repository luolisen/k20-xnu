#include <stdint.h>
#include <assert.h>
#include <string.h>
#include <stdio.h>
#include "p1-join.h"
int main(void)
{
    uint8_t box[P1_JOIN_BYTES]={0};
    char wire[128];
    for(unsigned i=0;i<=34;++i)for(unsigned j=0;j<=65;++j){
        snprintf(wire,5,"%02x%02x",i,j);
        memset(wire+4,'Z',i+j);
        wire[i+j+4]=0;
        assert(!p1_join_pack(box,wire));
        box[0]=P1_JOIN_READY;
        int pass=i>=1 && i<=32 && j>=8 && j<=63;
        assert(p1_join_pack(box,wire)==pass);
        if(pass){
            assert(box[1]==i && box[2]==j && !memcmp(box+3,wire+4,i+j));
            box[0]=P1_JOIN_POSTED;
            assert(!p1_join_pack(box,wire));
            box[0]=P1_JOIN_READY;
            wire[i+j+3]=0;
            assert(!p1_join_pack(box,wire));
        }
        p1_join_clear(box,sizeof box);
        for(unsigned z=0;z<sizeof box;z++)assert(!box[z]);
    }
    box[0]=P1_JOIN_READY;
    assert(!p1_join_pack(box,"0108abcd\nefgh"));
    assert(!p1_join_pack(box,"0108abcdefghij"));
    assert(!p1_join_pack(box,"0g08abcdefghi"));
    return 0;
}
