/* Read only from the one unmounted, kernel-write-protected Android volume.
 * Keep the identical range checks for the file-backed integration test. */
#define _GNU_SOURCE
#define _FILE_OFFSET_BITS 64
#include <fcntl.h>
#include <stdint.h>
#include <sys/stat.h>
#include <sys/ioctl.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <errno.h>
#include <string.h>
#ifndef P1_FILE_TEST
#include <linux/fs.h>
#include <sys/sysmacros.h>
#endif
struct plan { uint8_t magic[8];uint64_t size,ranges; };
struct range { uint64_t off,length; };
static uint8_t buf[1<<20];
static int copy(int fd, void *p, size_t n, int wr) {
    uint8_t *b=p;
    while(n){
        ssize_t r=wr?write(fd,b,n):read(fd,b,n);
        if(r<0 && errno==EINTR)continue;
        if(r<=0)return 0;
        b+=r;n-=(size_t)r;
    }
    return 1;
}
#define NEED(a) do{ if(!(a)){dprintf(2,"p1reader: guard %d failed\n",__LINE__);return 1;} }while(0)
int main(int argc,char **argv) {
    NEED(argc==3);
    int m=open(argv[1],O_RDONLY|O_NOFOLLOW|O_CLOEXEC);
    struct stat st;struct plan h;
    NEED(m>=0 && fstat(m,&st)==0 && S_ISREG(st.st_mode) && st.st_nlink==1);
    NEED(copy(m,&h,sizeof(h),0) && !memcmp(h.magic,"K20BACK1",8) &&
         h.ranges && h.ranges<=2000000 && h.size>0 && !(h.size&4095) &&
         h.size<(1ULL<<43) && (uint64_t)st.st_size==sizeof(h)+h.ranges*sizeof(struct range));
    struct range *runs=calloc((size_t)h.ranges,sizeof(*runs));
    NEED(runs && copy(m,runs,h.ranges*sizeof(*runs),0) && close(m)==0);
    uint64_t end=0;
    for(uint64_t i=0;i<h.ranges;i++){
        uint64_t off=runs[i].off,n=runs[i].length;
        NEED((i?off>end:off==0) && n && !((off|n)&4095) && off<h.size && n<=h.size-off);
        end=off+n;
    }
    NEED(end==h.size);
#ifdef P1_FILE_TEST
    int src=open(argv[2],O_RDONLY|O_NOFOLLOW);
    NEED(src>=0 && fstat(src,&st)==0 && S_ISREG(st.st_mode) && (uint64_t)st.st_size==h.size);
#else
    NEED(!strcmp(argv[2],"/dev/block/sda31"));
    int src=open("/dev/block/sda31",O_RDONLY|O_NOFOLLOW|O_EXCL|O_CLOEXEC);
    uint64_t size=0;int ro=0,bs=0;
    NEED(src>=0 && fstat(src,&st)==0 && S_ISBLK(st.st_mode));
    FILE *dev=fopen("/sys/class/block/sda31/dev","re");unsigned ma=0,mi=0;
    NEED(dev && fscanf(dev,"%u:%u",&ma,&mi)==2 && !fclose(dev));
    NEED(major(st.st_rdev)==ma && minor(st.st_rdev)==mi);
    NEED(!ioctl(src,BLKROGET,&ro) && ro==1 && !ioctl(src,BLKSSZGET,&bs) && bs==4096 &&
         !ioctl(src,BLKGETSIZE64,&size) && size==h.size);
#endif
    for(uint64_t i=0;i<h.ranges;i++){
        uint64_t left=runs[i].length;
        NEED(lseek(src,(off_t)runs[i].off,SEEK_SET)==(off_t)runs[i].off);
        while(left){
            size_t n=left>sizeof(buf)?sizeof(buf):(size_t)left;
            NEED(copy(src,buf,n,0) && copy(STDOUT_FILENO,buf,n,1));
            left-=n;
        }
    }
    free(runs);NEED(!close(src));return 0;
}
