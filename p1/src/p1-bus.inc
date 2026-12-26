/* The HFSX device presented to the kernel lives on the loader side of the
 * existing 4 MiB mailbox. This backend has no UEFI write primitives. The
 * physical BlockIO array is never indexed by the synthetic device's slot. */
#define P1_BUS_LAB_SIZE (512ULL<<20)
#define P1_BUS_RAM_TAG 0x524d3150u
static struct {
    uint8_t *ram;
    uint64_t blocks,reads,writes,bytes,flushes,errors;
    uint32_t slot;
} p1_bus;

static int p1_bus_publish(uint64_t address)
{
    uint32_t i=block_shared.parts;
    if (!address || (address&4095) || address>~0ULL-P1_BUS_LAB_SIZE ||
        i==0 || i>=BLOCK_MAX_PARTS || block_shared.write_part_plus_one || block_write_requested) return 0;
    for (uint32_t k=0;k<i;k++)
        if (!memcmp(block_shared.part[k].name,"p1data",7)) return 0;
    struct loader_block_part *bp=&block_shared.part[i];
    memset(bp,0,sizeof(*bp));
    memcpy(bp->name,"p1data",7);
    bp->block_size=4096;
    bp->blocks=P1_BUS_LAB_SIZE/4096;
    bp->unit=0xffff; bp->lun=0xff; bp->reserved=P1_BUS_RAM_TAG;
    p1_bus.ram=(uint8_t *)(uintptr_t)address;
    p1_bus.blocks=bp->blocks;
    p1_bus.slot=i;
    block_bios[i]=NULL;
    block_shared.parts=i+1;
    block_shared.write_part_plus_one=i+1;
    block_shared.write_first=0;
    block_shared.write_caps=BLOCK_CAN_FAST;
    clean_dcache((uint64_t)(uintptr_t)&block_shared,(uint64_t)(uintptr_t)&block_shared+sizeof(block_shared));
    return 1;
}

static int p1_bus_request(uint32_t part,uint32_t op,uint64_t lba,uint64_t count)
{
    if(!p1_bus.ram || part!=p1_bus.slot || part>=BLOCK_MAX_PARTS || block_bios[part] ||
       !count || count>BLOCK_BUFFER_SIZE/4096 || lba>=p1_bus.blocks ||
       count>p1_bus.blocks-lba || p1_bus.blocks!=P1_BUS_LAB_SIZE/4096)return 0;
    uint64_t bytes=count*4096;
    uint8_t *p=p1_bus.ram+lba*4096;
    uint64_t bounce=(uint64_t)(uintptr_t)block_buffer;
    if(op==BLOCK_OP_READ) {
        memcpy(block_buffer,p,bytes);
        clean_dcache(bounce,bounce+bytes);
        p1_bus.reads++;
    } else if(op==BLOCK_OP_WRITE_FAST || op==BLOCK_OP_WRITE) {
        flush_dcache(bounce,bounce+bytes);
        memcpy(p,block_buffer,bytes);
        clean_dcache((uint64_t)(uintptr_t)p,(uint64_t)(uintptr_t)p+bytes);
        if (op==BLOCK_OP_WRITE && memcmp(p,block_buffer,bytes))return 0;
        p1_bus.writes++;p1_bus.bytes+=bytes;
    } else if(op==BLOCK_OP_FLUSH && lba==0 && count==1) {
        __atomic_thread_fence(__ATOMIC_SEQ_CST);
        p1_bus.flushes++;
    } else return 0;
    return 1;
}
