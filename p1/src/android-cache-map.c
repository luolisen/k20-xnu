/* Validate a dedicated F2FS file against the corresponding read-only UFS
 * bytes. No block writes. Never exports file contents, only extent tuples. */
#define _FILE_OFFSET_BITS 64
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <linux/fiemap.h>
#include <linux/fs.h>
#include <linux/f2fs.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>

#define BS 4096u
#define MAX_EXT 16384u
#define CHUNK (1024u * 1024)
static unsigned char left[CHUNK], right[CHUNK];
#define REQUIRE(c,m) do {if (!(c)) {fprintf(stderr,"cache: %s (errno %d)\n",m,errno); return 1;}} while (0)

int main(int argc,char **argv) {
    REQUIRE(argc==3 && strlen(argv[1])==64 && strspn(argv[1],"0123456789abcdef")==64,"invalid cache name");
#ifdef P1_OFFLINE
    const int lab=!strcmp(argv[2],"offline-file");
    const int audit=1;
    REQUIRE(lab || !strcmp(argv[2],"offline-system"),"offline audit required");
    char path[160];
    snprintf(path,sizeof(path),"/tmp/k20-rollback/media/local/k20-xnu-p1/%s.%s",argv[1],lab?"p1test":"apfs");
#else
    const int lab=!strcmp(argv[2],"audit-data") || !strcmp(argv[2],"map-data");
    const int audit=!strcmp(argv[2],"audit") || !strcmp(argv[2],"audit-data");
    REQUIRE(lab || audit || !strcmp(argv[2],"map"),"unknown operation");
    char path[160];
    snprintf(path,sizeof(path),"/data/local/k20-xnu-p1/%s.%s",argv[1],lab?"hfsx":"apfs");
#endif
    int fd=open(path,O_RDONLY|O_CLOEXEC|O_NOFOLLOW);
    struct stat file,disk;
    REQUIRE(fd>=0 && !fstat(fd,&file) && S_ISREG(file.st_mode) && file.st_uid==0 &&
        file.st_nlink==1 && (file.st_mode&0777)==0600 && file.st_size>0 && !(file.st_size%BS),"file geometry");
    int raw=open("/dev/block/sda31",O_RDONLY|O_CLOEXEC|O_NOFOLLOW);
    uint64_t bytes=0;
    REQUIRE(raw>=0 && !fstat(raw,&disk) && S_ISBLK(disk.st_mode) && disk.st_rdev==file.st_dev &&
        !ioctl(raw,BLKGETSIZE64,&bytes) && bytes && !(bytes%BS),"inconsistent backing device");
#ifdef P1_OFFLINE
    int ro=0;
    REQUIRE(!ioctl(raw,BLKROGET,&ro) && ro==1 && (!lab || file.st_size==(512LL<<20)+4*BS),"offline read-only test file");
#else
    REQUIRE(!lab || file.st_size==(512LL<<20),"wrong lab file size");
#endif
    int flags=0;
    REQUIRE(!ioctl(fd,FS_IOC_GETFLAGS,&flags) && !(flags&FS_ENCRYPT_FL),"unsupported encrypted file");
#ifdef P1_OFFLINE
    REQUIRE(!(flags&(FS_COMPR_FL|FS_VERITY_FL)),"compressed or verified file");
#endif
    size_t n=sizeof(struct fiemap)+MAX_EXT*sizeof(struct fiemap_extent);
    struct fiemap *m=calloc(1,n);
    REQUIRE(m,"allocation");
    m->fm_length=FIEMAP_MAX_OFFSET;m->fm_flags=FIEMAP_FLAG_SYNC;m->fm_extent_count=MAX_EXT;
    REQUIRE(!ioctl(fd,FS_IOC_FIEMAP,m) && m->fm_mapped_extents && m->fm_mapped_extents<=MAX_EXT,"FIEMAP");
    uint64_t end=0;
    for (unsigned i=0;i<m->fm_mapped_extents;i++) {
        struct fiemap_extent *e=m->fm_extents+i;
        if(e->fe_flags || i+1==m->fm_mapped_extents) fprintf(stderr,"flags=0x%x, index=%u of %u\n",e->fe_flags,i,m->fm_mapped_extents);
        REQUIRE((e->fe_flags&~FIEMAP_EXTENT_MERGED)==(i+1==m->fm_mapped_extents?FIEMAP_EXTENT_LAST:0),"unsupported extent type");
        REQUIRE(e->fe_logical==end && e->fe_physical && e->fe_length && !(e->fe_physical%BS) &&
            !(e->fe_length%BS) && e->fe_physical<bytes && e->fe_length<=bytes-e->fe_physical &&
            end<=(uint64_t)file.st_size && e->fe_length<=(uint64_t)file.st_size-end,"invalid extent");
        if (audit) for(uint64_t j=0;j<e->fe_length;) {
            size_t k=(e->fe_length-j)>CHUNK?CHUNK:e->fe_length-j;
            REQUIRE(pread(fd,left,k,end+j)==(ssize_t)k && pread(raw,right,k,e->fe_physical+j)==(ssize_t)k &&
                !memcmp(left,right,k),"physical data differs from file");
            j+=k;
        }
        printf("%llu %llu %llu\n",(unsigned long long)(end/BS),(unsigned long long)(e->fe_physical/BS),(unsigned long long)(e->fe_length/BS));
        end+=e->fe_length;
    }
    REQUIRE(end==(uint64_t)file.st_size,"short map");
    printf("OK %llu %llu %u\n",(unsigned long long)bytes,(unsigned long long)end,m->fm_mapped_extents);
    free(m);close(fd);close(raw);return 0;
}
