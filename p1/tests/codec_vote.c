#include <assert.h>
#include <stdio.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
static unsigned scenario,fail_at,step,issued,raw[3],held,history[32],quarantine,slept,shared;
static bool raphael_rpmh_faulted;
static unsigned isolated,clock_value,clock_writes;
static const char *inject;
static struct {bool active,failed;unsigned dirty[4];} raphael_camera_power;
static bool av;
static unsigned store_bus;
static void tell(const char *s,...){assert(s && held);}
static struct {unsigned base;} rsc;
static int rpmh_lock;
struct cmd_db_entry {unsigned address;};
static bool hakios_is_raphael(void){return scenario!=1;}
static bool PE_parse_boot_argn(const char *key,uint32_t *v,unsigned n){
    assert(n==4);
    if(isolated){
        if(inject && !strcmp(key,inject)){*v=99;return true;}
        if(av && store_bus){
            static const struct {const char *name;unsigned val;} flags[]={
                {"p1_slim",10},{"p1_av",2},{"cam",5},{"cam_session",1},{"cam_af",3},
                {"cam_warmup",4},{"sound",4},{"sound_below",240},{"sound_gain",0},{"ufs",2},
                {"wifi",1},{"adsp",1},{"p1_rmtfs",1},{"ipa_preboot",2},{"modem",0},{"ufs_write",0}};
            for(unsigned i=0;i<sizeof(flags)/sizeof(*flags);++i)if(!strcmp(key,flags[i].name)){
                *v=flags[i].val;return true;
            }
            if(!strcmp(key,"p1_bus")){*v=store_bus;return true;}
            if(!strcmp(key,"p1_md")){*v=store_bus==2;return true;}
            if(!strcmp(key,"p1_inline") && store_bus==2){*v=1;return true;}
            if(!strcmp(key,"p1_gen") && store_bus==2){*v=0;return true;}
            return false;
        }
        if(av){
            static const struct {const char *name;unsigned val;} flags[]={
                {"p1_slim",10},{"p1_av",1},{"cam",5},{"cam_session",1},{"cam_front_session",1},
                {"cam_af",3},{"cam_warmup",4},{"p1_ui_guard",1},{"p1_camdiag",1},
                {"sound",4},{"sound_below",240},{"sound_gain",0}};
            for(unsigned i=0;i<sizeof(flags)/sizeof(*flags);++i)if(!strcmp(key,flags[i].name)){
                *v=flags[i].val;return true;
            }
        }
        if(!strcmp(key,"p1_slim")){*v=8;return true;}
        if(!strcmp(key,"adsp")||!strcmp(key,"p1_rmtfs")){*v=1;return true;}
        if(!strcmp(key,"ipa_preboot")){*v=2;return true;}
        if(!strcmp(key,"ufs_write")||!strcmp(key,"modem")){*v=0;return true;}
        return false;
    }
    if(!strcmp(key,"cam")){*v=shared?5:6;return scenario==2||shared;}
    if(!strcmp(key,"cam_session")){*v=shared==2?0:1;return shared!=3;}
    if(!strcmp(key,"mic"))return scenario==3;
    if(!strcmp(key,"p1_slim")){*v=scenario==4?6:7;return scenario!=5;}
    assert(!strcmp(key,"ufs_write"));*v=scenario==6;return scenario!=7;
}
static void lck_mtx_lock(int *p){assert(p==&rpmh_lock && !held);held=1;}
static void lck_mtx_unlock(int *p){assert(p==&rpmh_lock && held);held=0;}
static void need(void *r){assert(r==&rsc && held);}
static const struct cmd_db_entry *rpmh_resource(const char *s,unsigned a){
    if(isolated && !strcmp(s,"lnbclka2")) {
        static struct cmd_db_entry clk;
        assert(held && !a);clk.address=isolated==2?0x40000:isolated==3?0x40104:0x40100;
        return isolated==4?NULL:&clk;
    }
    assert(held && !strcmp(s,"bobc1") && !a);
    static struct cmd_db_entry e;
    e.address=scenario==8?0x40001:scenario==9?0x50000:0x40000;
    return scenario==10?NULL:&e;
}
static bool pass(void){
    assert(held && !raphael_rpmh_faulted);
    if (++step!=fail_at)return true;
    if(quarantine)raphael_rpmh_faulted=true;
    return false;
}
static bool raphael_rpmh_read_locked(unsigned addr,uint32_t *v){
    if(addr==0x40104 && isolated){*v=clock_value;return pass();}
    assert(addr>=0x40000&&addr<=0x40008&&!(addr&3));
    *v=raw[(addr-0x40000)/4];return pass();
}
static bool raphael_rpmh_decode_vrm(uint32_t r,unsigned i,uint32_t *v){
    assert(i<3);*v=r;return pass();
}
static bool raphael_rpmh_write_locked(unsigned addr,uint32_t v){
    if(addr==0x40104 && isolated){assert(v<=1 && !!v!=!!clock_value);clock_value=v;clock_writes++;return pass();}
    assert(addr>=0x40000&&addr<=0x40008&&!(addr&3));
    unsigned i=(addr-0x40000)/4;assert(issued<32);
    assert(!v||(i==0?v==3300:i==1?v==1:v==2));
    assert(i==1||!raw[1]);
    if(i==1&&v)assert(raw[0]==3300&&raw[2]==2);
    history[issued++]=2*i+!!v;raw[i]=v;return pass();
}
static void sleep_ms(uint32_t);
#include "p1-codec-vote.inc"
static void sleep_ms(uint32_t ms) {
    assert(!held && (ms==5||ms==10));
    ++slept;
    if(ms==10 && slept==7 && shared==1)raphael_camera_power.active=false;
    if(ms==5 && slept==9 && shared==1){
        unsigned dirty=7;
        assert(hakios_raphael_tavil_vote(false,&dirty)&&!dirty);
    }
}
static void reset(unsigned test,unsigned failure){
    fail_at=failure;step=issued=0;scenario=test;
    memset(&p1_codec_rail,0,sizeof p1_codec_rail);
    memset(raw,0,sizeof raw);
    rsc.base=test!=11;raphael_rpmh_faulted=test==12;
    memset(&raphael_camera_power,0,sizeof raphael_camera_power);
    raphael_camera_power.active=test==13;
    if(test>=14)raw[test-14]=1;
}
static void clock_cases(void) {
    unsigned rails=0,d=0;
    const char *bad[]={"p1_slim","ufs_write","adsp","modem","p1_rmtfs","ipa_preboot","mic","cam",
        "cam_session","cam_front_session","cam_hall","cam_front_probe","cam_front_motor","sound",
        "p1_bus","var_hfs","p1_join","loader_return_after"};
    shared=quarantine=0;isolated=1;
    for(unsigned i=0;i<sizeof(bad)/sizeof(*bad);++i){
        reset(0,0);inject=bad[i];
        assert(!hakios_raphael_tavil_vote(true,&rails) && !issued && !held);
    }
    inject=NULL;reset(0,0);
    assert(!hakios_raphael_tavil_clock(true,&d));
    assert(hakios_raphael_tavil_vote(true,&rails)&&rails==7);
    for(isolated=2;isolated<=4;isolated++)
        assert(!hakios_raphael_tavil_clock(true,&d) && !d && !clock_writes);
    isolated=1;clock_value=1;
    assert(!hakios_raphael_tavil_clock(true,&d)&&!d&&!clock_writes);
    assert(!hakios_raphael_tavil_clock(false,&d)&&!d&&clock_value==1);
    clock_value=0;
    for(unsigned at=0;at<=10;++at) {
        step=0;fail_at=at;clock_writes=0;
        bool ok=hakios_raphael_tavil_clock(true,&d);
        if(ok) {
            assert(d && clock_value && !hakios_raphael_tavil_vote(false,&rails) && rails==7);
            assert(!hakios_raphael_tavil_clock(true,&d) && d);
            ok=hakios_raphael_tavil_clock(false,&d);
        }
        assert(ok==(at==0));
        if(d)assert(hakios_raphael_tavil_clock(false,&d));
        assert(!d&&!clock_value&&!held && clock_writes==(at==1||at==2?0:2));
    }
    fail_at=0;
    assert(hakios_raphael_tavil_vote(false,&rails)&&!rails);
    isolated=0;
    puts("18 isolation gates, occupied clock and 10 clock faults passed");
}
static bool camera(bool on) {
    lck_mtx_lock(&rpmh_lock);
    if(on && !raphael_camera_power.active) {
        assert(p1_camera_wait_for_codec());
        raphael_camera_power.active=true;
    }
    bool ok=p1_bob_camera_step(!on);
    lck_mtx_unlock(&rpmh_lock);return ok;
}
static bool consumer(unsigned id,bool on,unsigned *d) {
    return id==1?camera(on):hakios_raphael_tavil_vote(on,d);
}
static void joint_cases(void) {
    const char *bad[]={"cam","cam_front_session","cam_session","cam_af","cam_warmup","p1_ui_guard",
        "p1_camdiag","p1_av","sound","sound_gain","sound_below","ufs_write","modem","ipa_preboot",
        "p1_rmtfs","adsp","cam_hall","cam_front_probe","cam_front_motor","mic","var_hfs","p1_bus",
        "p1_join","p1_cycle","p1_retract","p1_from_top","loader_return_after"};
    isolated=1;av=true;shared=quarantine=0;
    unsigned d=0,clk=0;
    for(unsigned i=0;i<sizeof(bad)/sizeof(*bad);++i) {
        if(store_bus && !strcmp(bad[i],"var_hfs"))continue; /* volume name checked by media and loader */
        inject=bad[i];reset(0,0);
        assert(!p1_av_profile() && !hakios_raphael_tavil_vote(true,&d) && !issued);
    }
    if(store_bus) {
        const char *more[]={"p1_slim","p1_md","p1_inline","p1_gen","ufs","wifi","touch_lat","touch_exit",
            "cam_front_shot","p1_cut","p1_gsi","p1_wan","ufs_native","rec_secs","p1_rf","p1_nfc","p1_hobs"};
        for(unsigned i=0;i<sizeof(more)/sizeof(*more);i++){
            inject=more[i];reset(0,0);
            assert(!p1_av_profile() && !hakios_raphael_tavil_vote(true,&d) && !issued);
        }
    }
    inject=NULL;
    for(unsigned f=14;f<=16;f++) {
        reset(f,0);assert(!camera(true)&&!issued&&camera(false));
        assert(!hakios_raphael_tavil_vote(true,&d)&&!d&&!issued);
    }
    reset(13,0);assert(camera(false)&&!issued);
    for(unsigned first=1;first<=2;first++)for(unsigned last=1;last<=2;last++){
        reset(0,0);assert(consumer(first,true,&d)&&issued==3&&p1_codec_rail.owners==first);
        if(first==1)assert(!hakios_raphael_tavil_clock(true,&clk));
        assert(consumer(3-first,true,&d)&&d==7&&issued==3&&p1_codec_rail.owners==3);
        assert(!consumer(2,true,&d)&&d==7&&issued==3);
        assert(hakios_raphael_tavil_clock(true,&clk)&&clk);
        assert(!consumer(2,false,&d)&&d==7);
        if(last==1)assert(hakios_raphael_tavil_clock(false,&clk)&&!clk);
        assert(consumer(3-last,false,&d)&&issued==3&&p1_codec_rail.owners==last);
        if(last==2)assert(hakios_raphael_tavil_clock(false,&clk)&&!clk);
        else assert(!d&&!hakios_raphael_tavil_clock(true,&clk));
        assert(consumer(last,false,&d)&&!d&&!p1_codec_rail.owners&&issued==6);
        assert(!raphael_camera_power.dirty[1]&&!clock_value&&!held);
        assert(!consumer(2,false,&d)&&camera(false)&&issued==6);
    }
    for(unsigned first=1;first<=2;++first) {
        for(unsigned at=1;at<=6;++at){
            reset(0,0);assert(consumer(first,true,&d));
            fail_at=step+at;assert(!consumer(3-first,true,&d));
            assert(p1_codec_rail.owners==first&&issued==3);
            if(first==1)assert(!d);
            else assert(camera(false)&&issued==3);
            assert(consumer(first,false,&d)&&!p1_codec_rail.owners&&issued==6);
        }
        for(unsigned at=1;at<=30;++at) {
            reset(0,at);bool acquired=consumer(first,true,&d);
            if(acquired)assert(!consumer(first,false,&d));
            if(p1_codec_rail.owners)assert(consumer(first,false,&d));
            assert(!held&&!p1_codec_rail.owners&&!p1_codec_rail.dirty&&!raw[0]&&!raw[1]&&!raw[2]);
        }
    }
    reset(0,0);assert(camera(true));raw[0]=3333;
    assert(!consumer(2,true,&d)&&!d&&issued==3);
    assert(!camera(false)&&issued==3&&raphael_camera_power.dirty[1]);
    raw[0]=3300;assert(camera(false)&&issued==6);
    av=false;isolated=0;clock_writes=0;
    printf("bus %u: %u A/V gates, 4 owner orders, 72 joint transfer faults passed\n",store_bus,store_bus?43:27);
}
int main(void){
    joint_cases();
    store_bus=2;joint_cases();
    store_bus=3;joint_cases();
    store_bus=0;
    clock_cases();
    unsigned dirty=0;
    for(unsigned i=1;i<=16;i++){
        reset(i,0);
        assert(!hakios_raphael_tavil_vote(true,&dirty)&&!issued&&!held&&!p1_codec_rail.held);
    }
    reset(0,0);
    assert(!hakios_raphael_tavil_vote(true,NULL));
    assert(!hakios_raphael_tavil_vote(false,&dirty));
    assert(hakios_raphael_tavil_vote(true,&dirty)&&dirty==7);
    assert(!hakios_raphael_tavil_vote(true,&dirty)&&dirty==7&&issued==3);
    assert(hakios_raphael_tavil_vote(false,&dirty)&&!dirty);
    unsigned last=step;
    const unsigned seq[]={1,5,3,2,4,0};
    assert(issued==6&&!memcmp(history,seq,sizeof seq));
    for(quarantine=0;quarantine<2;quarantine++)for(unsigned i=1;i<=last;i++) {
        reset(0,i);
        bool ok=hakios_raphael_tavil_vote(true,&dirty);
        if(ok)assert(!hakios_raphael_tavil_vote(false,&dirty));
        if(quarantine){
            assert(raphael_rpmh_faulted&&step==i);
            assert(!hakios_raphael_tavil_vote(true,&dirty)&&step==i);
        }else{
            if(dirty)assert(hakios_raphael_tavil_vote(false,&dirty));
            assert(!dirty&&!p1_codec_rail.held&&!raw[0]&&!raw[1]&&!raw[2]);
        }
        assert(!held);
    }
    unsigned polls=0;
    quarantine=0;
    for(shared=2;shared<=3;shared++){
        reset(0,0); assert(!hakios_raphael_tavil_vote(true,&dirty)&&!issued);
    }
    shared=1;reset(13,0);slept=0;
    assert(hakios_raphael_tavil_window(&polls)&&polls==7&&!held&&!issued);
    raphael_camera_power.active=true;
    assert(!hakios_raphael_tavil_vote(true,&dirty)&&!issued);
    assert(!hakios_raphael_tavil_window(&polls)&&polls==600&&!held&&!issued);
    raphael_camera_power.active=false;
    assert(hakios_raphael_tavil_vote(true,&dirty)&&dirty==7);
    slept=0;lck_mtx_lock(&rpmh_lock);
    assert(p1_camera_wait_for_codec()&&slept==9&&held&&!p1_codec_rail.held);
    lck_mtx_unlock(&rpmh_lock);
    shared=0;reset(0,0);slept=0;
    assert(hakios_raphael_tavil_vote(true,&dirty)&&dirty==7);
    lck_mtx_lock(&rpmh_lock);
    assert(!p1_camera_wait_for_codec()&&slept==100&&held);
    lck_mtx_unlock(&rpmh_lock);
    assert(hakios_raphael_tavil_vote(false,&dirty)&&!dirty);
    printf("Tavil VRM: 16 ownership gates and %u transfer faults passed, shared rail races passed\n",2*last);
}
