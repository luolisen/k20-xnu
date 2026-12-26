#include <stdarg.h>
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <stdio.h>
typedef uintptr_t vm_offset_t;
static unsigned maps,reads,lines,ticks,fail,change;
static const char *bad;
static bool hakios_is_raphael(void){return true;}
static bool PE_parse_boot_argn(const char *key,uint32_t *v,unsigned n){
    assert(n==4);
    if(bad&&!strcmp(key,bad)){*v=42;return true;}
    if(!strcmp(key,"ufs_write")||!strcmp(key,"modem")||!strcmp(key,"adsp")){*v=0;return true;}
    if(!strcmp(key,"ufs")||!strcmp(key,"ipa_preboot")){*v=2;return true;}
    if(!strcmp(key,"p1_rmtfs")){*v=1;return true;}
    return false;
}
static void say(const char *s,...){assert(!strncmp(s,"P1nfc:",6));++lines;}
static void spin_us(unsigned us){assert(us==100);++ticks;}
static vm_offset_t raphael_camera_map(uint32_t addr,unsigned size){
    static const unsigned expected[]={0x03927000,0x03928000,0x0352f000,0x03530000,0x03967000};
    assert(maps<5 && addr==expected[maps] && size==4096);++maps;
    return fail==maps?0:maps*4096;
}
static uint32_t rd(vm_offset_t a){
    assert(a>=4096 && a<=maps*4096+8 && !(a&3) && (a%4096)<=8);
    return (++reads==change)?2:1;
}
/* Link only read primitives. Unexpected MMIO writes break this build. */
#include "p1-nfc.inc"
int main(void){
    const char *names[]={"ufs_write","ufs","p1_rmtfs","modem","adsp","ipa_preboot","cam","cam_hall",
        "cam_front_session","p1_slim","sound","mic","btr","p1_av","var_hfs","p1_bus","p1_join","loader_return_after"};
    for(unsigned i=0;i<sizeof(names)/sizeof(*names);++i){bad=names[i];p1_nfc_probe(1);assert(!maps&&!reads);}
    bad=NULL;p1_nfc_probe(0);p1_nfc_probe(2);assert(!reads&&!maps);
    p1_nfc_probe(1);assert(maps==5 && reads==120 && lines==6 && ticks==7);
    struct p1_nfc n={0};
    for(fail=1;fail<=5;fail++){maps=reads=0;assert(!p1_nfc_scan(&n) && reads==3*(fail-1));}
    fail=0;
    for(change=1;change<=120;change++){maps=reads=0;assert(!p1_nfc_scan(&n));}
    puts("18 gates, 5 mapping failures, 120 changed readings passed");
}
