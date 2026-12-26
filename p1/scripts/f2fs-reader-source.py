"""Instrument the pinned fsck's verified bitmap, with regular-file-only input."""
from pathlib import Path
def edit(name,before,after):
    f=Path(name);text=f.read_text()
    if text.count(before)!=1:raise RuntimeError('source mismatch '+name+' '+before)
    f.write_text(text.replace(before,after))
edit('include/f2fs_fs.h','#define WITH_DUMP\n#define WITH_DEFRAG\n#define WITH_RESIZE\n#define WITH_SLOAD\n#define WITH_LABEL','/* audit reader only */')
f=Path('lib/libf2fs.c');s=f.read_text()
a=s.index('\tif (c.sparse_mode) {',s.index('int get_device_info(int i)'))
b=s.index('\tdev->fd = fd;',a)
s=s[:a]+'''    if (i || c.sparse_mode || c.func != FSCK || !c.dry_run) return -1;
    stat_buf=malloc(sizeof(*stat_buf));
    if (!stat_buf) return -1;
    fd=open(dev->path, O_NOFOLLOW | O_RDONLY);
    if (fd<0 || fstat(fd,stat_buf) || !S_ISREG(stat_buf->st_mode)) return -1;
'''+s[b:]
f.write_text(s)
edit('fsck/fsck.c','char *tree_mark;', 'static uint64_t p1_reserved;\nchar *tree_mark;')
edit('fsck/fsck.c','/* Is it reserved block? */\n\tif (blk_addr == NEW_ADDR) {', '/* Is it reserved block? */\n\tif (blk_addr == NEW_ADDR) {\n        p1_reserved++;')
edit('fsck/fsck.c','''fsck->sit_area_bitmap_sz) == 0x0) {
		printf("[Ok..]\\n");''','''fsck->sit_area_bitmap_sz) == 0x0) {
		printf("[Ok..]\\n");
        uint64_t allocated=0;
        for (uint64_t n=0;n<fsck->sit_area_bitmap_sz;n++) {
            allocated+=__builtin_popcount((unsigned char)fsck->sit_area_bitmap[n]);
        }
        printf("P1 audit: allocated=%llu reserved=%llu checkpoint=%llu main=%u map=%llu\\n",
               (unsigned long long)allocated,(unsigned long long)p1_reserved,
               (unsigned long long)sbi->total_valid_block_count,SM_I(sbi)->main_blkaddr,
               (unsigned long long)fsck->sit_area_bitmap_sz);
        if (allocated+p1_reserved!=sbi->total_valid_block_count) exit(80);
        FILE *map=fopen("verified.sit","wbx");
        if(!map || fwrite(fsck->sit_area_bitmap,1,fsck->sit_area_bitmap_sz,map)!=fsck->sit_area_bitmap_sz ||
           fflush(map) || fclose(map)) exit(81);''')
