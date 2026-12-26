/* Host-only cmd-db / RPMh fault injection. No access to device registers. */
#include <stdint.h>
#include <stdarg.h>
#include <stdlib.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
#include <stddef.h>
#include <stdio.h>
#ifndef __offsetof
#define __offsetof(t,f) offsetof(t,f)
#endif
static bool raphael=true;
static bool hakios_is_raphael(void) {return raphael;}
static void *ml_io_map_wcomb(uintptr_t a,unsigned n) {(void)a;(void)n;abort();}
#include "slpi-db.inc"
static int rpmh_lock;
static void lck_mtx_lock(int *v) {assert(!*v);*v=1;}
static void lck_mtx_unlock(int *v) {assert(*v);*v=0;}
static bool raphael_rpmh_faulted,commit_failed_write;
static struct {unsigned base;} rsc;
static struct cmd_db_header *db;
static struct cmd_db_entry *entries;
enum { XO, CX, MX };
static unsigned value[3],calls,fail,changes,trace[12],write_value[12],corrupt;
static void tell(const char *format,...) {(void)format;assert(rpmh_lock);}
static unsigned id(uint32_t address) {
    assert(rpmh_lock);
    for (unsigned i=0;i<3;i++) if(entries[i].address==address)return i;
    abort();
}
static bool raphael_rpmh_read_locked(uint32_t address,uint32_t *v) {
    unsigned i=id(address);
    if (++calls==fail) return false;
    *v=value[i]|0x80000000u;
    if(calls==corrupt)*v^=1;
    return true;
}
static bool raphael_rpmh_write_locked(uint32_t address,uint32_t v) {
    unsigned i=id(address);assert(i!=XO && changes<12);
    trace[changes]=i;write_value[changes++]=v;
    if(++calls==fail && !commit_failed_write)return false;
    value[i]=v;
    return calls!=fail;
}
#include "p1-slpi-proxy.inc"
static uint16_t *levels(unsigned i) {
    return (uint16_t *)(db->data+db->slave[0].data_offset+entries[i].offset);
}
static void reset(void) {
    assert(!rpmh_lock);
    memset(db,0,CMD_DB_SIZE);
    memcpy(db->magic,"\xdb\x30\003\014",4);
    db->slave[0]=(struct cmd_db_slave){.id=3,.count=3,.data_offset=128};
    entries=(struct cmd_db_entry *)db->data;
    const char *names[]={"xo.lvl","lcx.lvl","lmx.lvl"};
    for(unsigned i=0;i<3;i++) {
        strcpy(entries[i].id,names[i]);entries[i].address=0x30000u+16*i;
        entries[i].length=12;entries[i].offset=32*i;
        const uint16_t v[]={0,16,128,384,416,0};
        memcpy(levels(i),v,sizeof(v));
    }
    rsc.base=1;raphael=true;raphael_rpmh_faulted=commit_failed_write=false;
    calls=fail=changes=corrupt=0;value[XO]=3;value[CX]=1;value[MX]=0;
    p1_island_active=false;memset(p1_island,0,sizeof(p1_island));
}
int main(void) {
    db=calloc(1,CMD_DB_SIZE);assert(db);cmd_db=db;
    reset();
    assert(hakios_raphael_slpi_proxy(true) && p1_island_active && calls==7);
    assert(!hakios_raphael_slpi_proxy(true) && changes==2);
    assert(hakios_raphael_slpi_proxy(false) && !p1_island_active && changes==4 && calls==13);
    assert(trace[0]==MX && trace[1]==CX && trace[2]==CX && trace[3]==MX);
    assert(write_value[0]==3 && write_value[1]==3 && write_value[2]==1 && write_value[3]==0);
    assert(hakios_raphael_slpi_proxy(false) && changes==4);
    reset();value[CX]=4;value[MX]=3;
    assert(hakios_raphael_slpi_proxy(true) && p1_island[0].level==416 && !changes);
    assert(hakios_raphael_slpi_proxy(false) && !changes && value[CX]==4 && value[MX]==3);
    reset();assert(hakios_raphael_slpi_proxy(true));value[CX]=4;
    assert(!hakios_raphael_slpi_proxy(false) && p1_island_active && changes==2 && value[MX]==3 && value[CX]==4);
    value[CX]=3;assert(hakios_raphael_slpi_proxy(false));
    reset();assert(hakios_raphael_slpi_proxy(true));value[CX]=1;
    assert(hakios_raphael_slpi_proxy(false) && changes==3 && value[MX]==0);
    for(unsigned k=0;k<19;k++){
        reset();
        switch(k) {
            case 0:raphael=false;break;case 1:rsc.base=0;break;case 2:raphael_rpmh_faulted=true;break;
            case 3:value[XO]=2;break;case 4:value[XO]=0x13;break;case 5:value[CX]=5;break;
            case 6:value[MX]=16;break;case 7:entries[CX].address=entries[MX].address;break;
            case 8:entries[MX].address=entries[XO].address;break;case 9:entries[CX].id[0]='r';break;
            case 10:entries[MX].length=11;break;case 11:entries[CX].length=34;break;
            case 12:levels(MX)[3]=385;break;case 13:levels(CX)[3]=128;break;
            case 14:levels(MX)[0]=1;break;case 15:db->magic[0]=0;break;
            case 16:entries[XO].address++;break;case 17:db->slave[0].count=513;break;
            case 18:entries[CX].address=0x40000;break;
        }
        assert(!hakios_raphael_slpi_proxy(true) && !changes && !p1_island_active && !rpmh_lock);
    }
    for(unsigned after=0;after<2;after++)for(unsigned k=1;k<=13;k++){
        reset();fail=k;commit_failed_write=after;
        bool on=hakios_raphael_slpi_proxy(true);
        assert(on==(k>7));
        bool off=hakios_raphael_slpi_proxy(false);
        if(k>7)assert(!off && p1_island_active);
        if(k>=8 && k<=10)assert(value[MX]==3);
        fail=0;assert(hakios_raphael_slpi_proxy(false));
        assert(value[CX]==1 && value[MX]==0 && !p1_island_active && !rpmh_lock);
    }
    for(unsigned k=5;k<=7;k+=2) {
        reset();corrupt=k;
        assert(!hakios_raphael_slpi_proxy(true) && !p1_island_active && value[CX]==1 && value[MX]==0);
    }
    free(db);puts("island order=MX,CX,CX,MX invalid=19 failures=26 mismatch=2");return 0;
}
