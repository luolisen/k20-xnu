#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdint.h>
#include "hakios.input.h"
#include "p1-input-owner.h"

static struct hakios_touch seen[16];
static unsigned count;
static void post(uint32_t kind,uint32_t id,uint32_t x,uint32_t y)
{
    assert(count<16);
    seen[count++]=(struct hakios_touch){.type=kind,.finger=id,.x=x,.y=y};
}
int main(void)
{
    for(unsigned takeover=0;takeover<=2;takeover++) {
        struct p1_input_owner owner={0};
        count=0;
        assert(p1_input_route(&owner,false,HAKIOS_TOUCH_MOVE,0,1,2,post)==EINVAL);
        assert(p1_input_route(&owner,false,HAKIOS_TOUCH_DOWN,2,1,2,post)==EINVAL);
        assert(p1_input_route(&owner,false,HAKIOS_BUTTON_DOWN,0,1,2,post)==EINVAL);
        assert(!count);
        for(unsigned i=0;i<2;i++) {
            assert(!p1_input_route(&owner,false,HAKIOS_TOUCH_DOWN,i,1,2,post));
            assert(p1_input_route(&owner,false,HAKIOS_TOUCH_DOWN,i,3,4,post)==EINVAL);
            assert(!p1_input_route(&owner,false,HAKIOS_TOUCH_MOVE,i,30+i,40+i,post));
        }
        assert(owner.down==3 && count==4);
        unsigned kind=takeover==2?HAKIOS_BUTTON_DOWN:HAKIOS_TOUCH_DOWN;
        assert(!p1_input_route(&owner,true,kind,takeover,80,90,post));
        assert(owner.state==1 && !owner.down && count==7);
        for(unsigned i=0;i<2;i++) {
            struct hakios_touch *e=&seen[4+i];
            assert(e->type==HAKIOS_TOUCH_UP && e->finger==i && e->x==30+i && e->y==40+i);
            assert(p1_input_route(&owner,false,HAKIOS_TOUCH_UP,i,0,0,post)==ECANCELED);
        }
        assert(seen[6].type==kind && seen[6].finger==takeover && seen[6].x==80);
        assert(!p1_input_route(&owner,true,takeover==2?HAKIOS_BUTTON_UP:HAKIOS_TOUCH_UP,takeover,80,90,post));
        assert(count==8 && owner.state==1);
    }
    struct p1_input_owner normal={.state=-1};
    assert(!p1_input_route(&normal,true,HAKIOS_TOUCH_DOWN,4,4,5,post));
    assert(!p1_input_route(&normal,false,HAKIOS_TOUCH_DOWN,1,0,0,post));
    assert(normal.state==-1 && !normal.down && count==10);
    puts("input ownership: two colliding contacts, button, ordinary path passed");
}
