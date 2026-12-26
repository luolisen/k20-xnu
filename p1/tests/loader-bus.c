/* Run the loader's production mailbox helpers on a disposable anonymous mapping. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#define BLOCK_MAX_PARTS 160
#define BLOCK_BUFFER_SIZE (4u<<20)
#define BLOCK_OP_READ 0
#define BLOCK_OP_WRITE 1
#define BLOCK_OP_WRITE_FAST 2
#define BLOCK_OP_FLUSH 3
#define BLOCK_CAN_FAST 1
struct loader_block_part {
    char name[36];uint32_t block_size;uint64_t blocks,start_lba;
    uint16_t unit;uint8_t lun,flags;uint32_t reserved;
};
static struct {uint32_t parts,write_part_plus_one,write_caps;uint64_t write_first;
    struct loader_block_part part[BLOCK_MAX_PARTS];} block_shared;
static void *block_bios[BLOCK_MAX_PARTS];
static _Alignas(8192) uint8_t block_buffer[BLOCK_BUFFER_SIZE];
static int block_write_requested;
static void clean_dcache(uint64_t a,uint64_t b){assert(a && b>a);}
static void flush_dcache(uint64_t a,uint64_t b){assert(a && b>a);}
#include "p1-bus.inc"
int main(void) {
    uint8_t *mem=mmap(NULL,P1_BUS_LAB_SIZE,PROT_READ|PROT_WRITE,MAP_ANON|MAP_PRIVATE,-1,0);
    assert(mem!=MAP_FAILED);
    uintptr_t a=(uintptr_t)mem;
    assert(!p1_bus_publish(0) && !p1_bus_publish(a));
    block_shared.parts=BLOCK_MAX_PARTS;assert(!p1_bus_publish(a));
    block_shared.parts=7;block_write_requested=1;assert(!p1_bus_publish(a));
    block_write_requested=0;assert(!p1_bus_publish(a+4) && !p1_bus_publish(UINT64_MAX-4095));
    strcpy(block_shared.part[4].name,"p1data");assert(!p1_bus_publish(a));
    strcpy(block_shared.part[4].name,"userdata");block_shared.write_part_plus_one=5;
    assert(!p1_bus_publish(a));block_shared.write_part_plus_one=0;
    assert(p1_bus_publish(a));assert(block_shared.parts==8 && block_shared.write_part_plus_one==8);
    assert(!p1_bus_publish(a));
    uint64_t end=P1_BUS_LAB_SIZE/4096;
    for(unsigned op=0;op<6;op++) {
        assert(!p1_bus_request(4,op,0,1));assert(!p1_bus_request(7,op,0,0));
        assert(!p1_bus_request(7,op,end,1));assert(!p1_bus_request(7,op,end-1,2));
        assert(!p1_bus_request(7,op,UINT64_MAX,1));assert(!p1_bus_request(7,op,0,UINT64_MAX));
        assert(!p1_bus_request(7,op,0,1025));assert(!p1_bus_request(200,op,0,1));
    }
    block_bios[7]=mem;assert(!p1_bus_request(7,1,0,1));block_bios[7]=NULL;
    memset(block_buffer,47,sizeof(block_buffer));assert(p1_bus_request(7,1,0,1024));
    assert(!memcmp(mem,block_buffer,sizeof(block_buffer)) && mem[sizeof(block_buffer)]==0);
    memset(block_buffer,193,4096);assert(p1_bus_request(7,2,end-1,1));
    assert(mem[P1_BUS_LAB_SIZE-4097]==0 && mem[P1_BUS_LAB_SIZE-1]==193);
    assert(!p1_bus_request(7,3,1,1) && !p1_bus_request(7,3,0,2) && !p1_bus_request(7,4,0,1));
    assert(p1_bus_request(7,3,0,1));memset(block_buffer,0,sizeof(block_buffer));
    assert(p1_bus_request(7,0,0,1024) && block_buffer[0]==47 && block_buffer[sizeof(block_buffer)-1]==47);
    assert(p1_bus_request(7,0,end-1,1) && block_buffer[4095]==193);
    assert(p1_bus.reads==2 && p1_bus.writes==2 && p1_bus.flushes==1 && p1_bus.bytes==sizeof(block_buffer)+4096);
    assert(!munmap(mem,P1_BUS_LAB_SIZE));
    puts("P1 RAM mailbox ABI, range, duplicate, alias, flush and round trip PASS");
}
