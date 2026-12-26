#include "p1-cache-map.h"

static efi_block_io *
p1_cache_partition(const struct p1_map *m)
{
    static const efi_guid part=EFI_PARTITION_INFO_GUID, blk=EFI_BLOCK_IO_GUID;
    uint64_t count=0,matches=0;
    efi_handle *handles=NULL;
    efi_block_io *found=NULL;
    if (EFI_ERROR(BS->locate_handle_buffer(ByProtocol,&part,NULL,&count,&handles))) return NULL;
    for (uint64_t i=0;i<count;i++) {
        efi_partition_info *info;
        efi_block_io *bio;
        char name[36];
        if (EFI_ERROR(BS->handle_protocol(handles[i],&part,(void **)&info)) || info->type!=2) continue;
        ufs_name(info,name,sizeof(name));
        if (!str_eq(name,"userdata")) continue;
        matches++;
        if (info->start_lba!=m->start || info->end_lba!=m->end ||
            memcmp(&info->type_guid,m->type,16) || memcmp(&info->unique_guid,m->unique,16) ||
            EFI_ERROR(BS->handle_protocol(handles[i],&blk,(void **)&bio)) || !bio->media ||
            !bio->read_blocks || !bio->media->logical || !bio->media->present ||
            bio->media->block_size!=4096 || bio->media->last_block!=m->end-m->start ||
            bio->media->io_align>8192) continue;
        found=bio;
    }
    BS->free_pool(handles);
    return matches==1?found:NULL;
}

/* The Android arm64 capabilities of this board include the IEEE CRC32 extension.
 * Only copy full, aligned sectors from the existing firmware DMA bounce buffer. */
static uint32_t
p1_copy_crc(uint64_t *out,const uint64_t *in,uint64_t bytes,uint32_t crc)
{
    for (;bytes;bytes-=32,in+=4,out+=4) {
        uint64_t a=in[0], b=in[1], c=in[2], d=in[3];
        out[0]=a; out[1]=b; out[2]=c; out[3]=d;
        __asm__ volatile(".arch_extension crc\n"
            "crc32x %w0, %w0, %1\ncrc32x %w0, %w0, %2\n"
            "crc32x %w0, %w0, %3\ncrc32x %w0, %w0, %4\n"
            :"+&r"(crc):"r"(a),"r"(b),"r"(c),"r"(d));
    }
    return crc;
}
static int
p1_read_file(const struct p1_map *m, uint8_t *dest)
{
    efi_block_io *bio=p1_cache_partition(m);
    if (!bio) {print("P1 UFS: partition identity or geometry mismatch\n");return 0;}
    uint32_t crc=0xffffffffu;
    uint64_t done=0;
    const struct p1_extent *e=(const struct p1_extent *)(m+1);
    for (uint32_t i=0;i<m->count;i++) {
        uint64_t lba=e[i].first,remaining=e[i].blocks;
        while (remaining) {
            uint64_t blocks=remaining>256?256:remaining;
            uint64_t n=blocks*4096;
            efi_status result=bio->read_blocks(bio,bio->media->media_id,lba,n,block_buffer);
            if (EFI_ERROR(result)) {print("P1 UFS: read failed at byte %d status %x\n",done,result);return 0;}
            crc=p1_copy_crc((uint64_t *)(dest+done),(const uint64_t *)block_buffer,n,crc);
            lba+=blocks; remaining-=blocks; done+=n;
            if (!(done&0xffffff)) wdt_pet();
        }
        wdt_pet();
    }
    if (done!=m->bytes || ~crc!=m->crc) {
        print("P1 UFS: stale or invalid cache, boot refused\n"); return 0;
    }
    return 1;
}

static int
p1_load_cache(const struct p1_map *m,uint32_t size)
{
    resident_rd_size=0;
    if (win_size<=RESIDENT_RD_OFFSET+RESIDENT_RD_RESERVE ||
        !p1_map_ok(m,size,win_size-RESIDENT_RD_OFFSET-RESIDENT_RD_RESERVE)) {
        print("P1 UFS: rejected cache map\n"); return 0;
    }
    uint64_t began=READ_SYSREG(CNTVCT_EL0),freq=READ_SYSREG(CNTFRQ_EL0);
    uint8_t *dest=(uint8_t *)(win_base+RESIDENT_RD_OFFSET);
    if (m->bytes<4096 || !p1_read_file(m,dest) || memcmp(dest+32,"NXSB",4)) return 0;
    uint64_t done=m->bytes;
    resident_rd_size=done;
    print("P1 UFS: system verified bytes=%d extents=%d crc=%x elapsed_ms=%d\n",
        done,(uint64_t)m->count,(uint64_t)m->crc,freq?(READ_SYSREG(CNTVCT_EL0)-began)*1000/freq:0);
    return 1;
}
