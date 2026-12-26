/* Execute the production AKM09970 transaction with fault injection. */
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <stdio.h>
typedef unsigned vm_offset_t;
struct raphael_probe_pin {vm_offset_t base; uint32_t cfg,io;};
struct raphael_i2c_bus {vm_offset_t sda,scl;};
static const unsigned p1_hall_addresses[]={8,16,24,32};
static unsigned registers[40], calls, fault, lease, voted, ids, wrong;
static unsigned mode, edges, samples, status, stuck, pending;
static uint64_t us;
static uint64_t ios_ms(void){return us/1000;}
static unsigned rd(unsigned a){
    assert(lease && a<40);
    if(a==20 && mode) return stuck?stuck==1:(pending && !samples)?0:(++edges%3)!=0;
    return registers[a];
}
static void wr(unsigned a,unsigned v){assert(lease && a<40);registers[a]=v;}
static void spin_us(unsigned n){assert(n);us+=n;}
static void say(const char *s,...){(void)s;}
static unsigned raphael_camera_map(unsigned address,unsigned sz){assert(sz==4096);return ++calls==fault?0:address;}
void hakios_p1_se4_enter(void){assert(!lease);lease=1;}
void hakios_p1_se4_leave(void){assert(lease);lease=0;}
bool hakios_p1_hall_vote(bool on){assert(lease && !rd(12));voted=on;return ++calls!=fault;}
static bool hakios_raphael_camera_rpmh_read(const char *name,unsigned f,uint32_t *v){
    assert(lease && !strcmp(name,"ldoc8") && f==1); *v=voted;return ++calls!=fault;
}
static bool raphael_probe_gpio(struct raphael_probe_pin *p,bool high){
    assert(p->base==8 && (!high || voted));wr(12,high?2:0);wr(8,512);return ++calls!=fault;
}
static int raphael_i2c_transfer(struct raphael_i2c_bus *b,unsigned addr,uint8_t *reg,unsigned n,uint8_t *id,unsigned m){
    assert(lease && voted && rd(12)==2 && b->sda==24 && b->scl==32);
    assert(addr==12 && (n==1 || n==2));
    if(*reg==0x21){
        if(++calls==fault)return 4;
        if(n==2){assert(!id && !m);mode=reg[1];assert(!mode || mode==14);}
        else{assert(m==1);*id=mode;}
        return 0;
    }
    if(*reg==0x17){
        assert(m==8 && mode==14 && n==1);samples++;
        id[1]=status;id[2]=0xff;id[3]=0xfd;id[7]=5;
        return ++calls==fault?4:0;
    }
    assert(n==1 && !*reg && m==2);ids++;id[0]=0x48;id[1]=wrong?0x80:0xc0;return ++calls==fault?4:0;
}
#include "../src/p1-hall.inc"
static void reset(void){
    us=mode=edges=samples=stuck=pending=0;status=1;
    calls=lease=voted=ids=wrong=fault=0;memset(registers,0,sizeof registers);
    for(unsigned i=0;i<4;i++){registers[8+i*8]=1;registers[12+i*8]=(i>=2);}
}
int main(void){
    reset();assert(p1_hall_probe(2) && ids==1 && !lease && !voted);
    unsigned total=calls;
    for(unsigned i=1;i<=total;i++){
        reset();fault=i;assert(!p1_hall_probe(2));assert(!lease && !voted && registers[8]==1 && registers[12]==0);
    }
    reset();wrong=1;assert(!p1_hall_probe(2) && ids==1 && !voted && !lease);
    reset();voted=1;assert(!p1_hall_probe(2) && voted && !ids && !lease);
    for(unsigned i=0;i<4;i++){
        reset();registers[8+8*i]=512;assert(!p1_hall_probe(2) && !voted && !ids && !lease);
        reset();registers[12+8*i]^=1;assert(!p1_hall_probe(2) && !voted && !ids && !lease);
    }
    reset();assert(!p1_hall_probe(0) && !ids && !calls);
    reset();assert(p1_hall_probe(3) && samples==8 && edges==24 && !mode && !voted && !lease);
    unsigned many=calls;
    for(unsigned i=1;i<=many;i++){
        reset();fault=i;assert(!p1_hall_probe(3));assert(!lease && !voted && registers[8]==1 && registers[12]==0);
    }
    reset();stuck=1;assert(!p1_hall_probe(3) && !samples && !mode && !lease && !voted);
    reset();pending=1;assert(p1_hall_probe(3) && samples==9 && edges==24 && !mode && !lease && !voted);
    reset();stuck=2;assert(!p1_hall_probe(3) && samples==1 && !mode && !lease && !voted && us<102000);
    reset();pending=1;status=3;assert(!p1_hall_probe(3) && samples==1 && !mode && !lease && !voted);
    unsigned invalid[]={0,3,0x81};
    for(unsigned i=0;i<3;i++){reset();status=invalid[i];assert(!p1_hall_probe(3) && samples==1 && !mode && !lease && !voted);}
    printf("AKM09970 sensor: %u faults, stuck IRQ and 3 invalid sample states rejected.\n",many);
    printf("AKM09970 ID: %u single faults, busy supply, wrong ID and 8 non-idle pin states rejected.\n",total);
}
