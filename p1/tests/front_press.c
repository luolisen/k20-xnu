#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <assert.h>
#include "../src/p1-position.h"
#include "../src/p1-front-press.h"
int main(void) {
    struct p1_curve curve={0};
    struct p1_press_cal c={0};
    uint8_t blob[78];
    assert(fread(blob,1,78,stdin)==78 && p1_curve_read(&curve,blob,78));
    struct p1_location loc;
    assert(p1_locate(&curve,curve.row[0],&loc));
    assert(fread(blob,1,78,stdin)==78 && p1_press_read(&c,&curve,blob,78));
    for (unsigned n=0;n<78;n++) {
        uint8_t old=blob[n];
        blob[n]^=1;assert(!p1_press_read(&c,&curve,blob,78));blob[n]=old;
        assert(!p1_press_read(&c,&curve,blob,n));
    }
    for(unsigned j=0;j<10;j++)for(unsigned k=0;k<3;k++){
        curve.row[j][k]^=1;assert(!p1_press_read(&c,&curve,blob,78));curve.row[j][k]^=1;
    }
    assert(p1_press_read(&c,&curve,blob,78));
    unsigned total=0,hits=0;
    int16_t item[5];
    for (;;) {
        size_t n=fread(item,1,sizeof(item),stdin);
        if (!n)break;
        assert(n==sizeof(item) && (item[3]==0 || item[3]==1));
        bool match=p1_press_match(&c,item,item[3]!=0);
        assert(match==item[4]);hits+=match;total++;
    }
    assert(feof(stdin) && !ferror(stdin) && total && hits && hits<total);
    printf("matched=%u hits=%u\n",total,hits);
}
