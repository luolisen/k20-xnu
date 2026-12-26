/* The real observer is compiled below with a restricted mock read interface. */
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <assert.h>
#include <string.h>
#define PMIC_REG_TYPE 4
#define PMIC_REG_STATUS1 8
#define PMIC_REG_VSET 64
#define PMIC_REG_MODE 69
struct peripheral {unsigned channel;bool found;};
struct bt_rail {unsigned ppid;const char *name;struct peripheral pmic;};
static unsigned fault,count,votes,calls,selected;
static unsigned g_arb_channels=4;
static bool hakios_is_raphael(void){return fault!=1;}
static bool bt_arb_setup(void){return fault!=2;}
static void bt_find_channel(struct bt_rail *r){
    assert(r->ppid==0x11d||r->ppid==0x5a0);
    selected=r->ppid==0x5a0;
    assert(selected==calls++);
    r->pmic.found=fault!=3;
    r->pmic.channel=(fault==4?4:1)+selected;
}
static const char *bt_spmi_read(struct peripheral *p,unsigned reg,uint8_t *v,unsigned n){
    assert(p->found && p->channel==1+selected);
    count++;
    if(fault==4+count)return "timeout";
    if(reg==4) {
        assert(n==2);
        v[0]=selected?41:3;v[1]=selected?5:10;
        if(fault==13)v[0]^=4;
        if(fault==14)v[1]^=1;
    } else if(reg==8){assert(n==1);v[0]=150;}
    else if(reg==64){assert(n==4);unsigned mv=selected?3312:1800;
        v[0]=v[2]=(uint8_t)mv;v[1]=v[3]=mv>>8;}
    else {assert(reg==69 && n==1);v[0]=6;}
    return NULL;
}
static bool hakios_raphael_camera_rpmh_read(const char *s,unsigned field,uint32_t *v){
    assert(!strcmp(s,"bobc1")&&field==votes++&&field<3);
    if(fault==15+field)return false;
    *v=field==0?3312:field==1?1:2;
    return true;
}
#define tell printf
@PRODUCTION@
int main(void) {
    uint32_t sample[6]={0};
    assert(!hakios_raphael_codec_supply(2,sample) && !hakios_raphael_codec_supply(0,NULL));
    for(fault=0;fault<18;fault++){
        votes=count=calls=0;
        p1_codec_supply_observe();
        assert(calls==(fault==1||fault==2?0u:2u));
        if(fault<=4 && fault)assert(!count);
        else if(fault==13||fault==14)assert(count==2);
        else if(fault>=5 && fault<=12)assert(count==(fault<9?fault: fault-4));
        else assert(count==8);
        assert(votes==(fault>=15?fault-14:3));
    }
}
