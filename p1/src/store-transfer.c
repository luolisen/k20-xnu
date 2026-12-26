/* Offline recovery transport. Two block device names only. The Mac creates
 * the program's immutable transfer plan at build time. No offset, path,
 * device, or length is read from the USB stream. A failed packet aborts.
 * A test binary is regular-file-only and cannot open any block device. */
#define _GNU_SOURCE
#define _FILE_OFFSET_BITS 64
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <stdint.h>
#include <stdio.h>
#include <unistd.h>
#include <inttypes.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <fcntl.h>
#ifndef P1_FILE_TEST
#include <linux/fs.h>
#include <sys/sysmacros.h>
#include <sys/vfs.h>
#endif
struct span {uint64_t start,bytes;};
#include "transfer-config.h"
#define B 4096ULL
#define MB (1024ULL*1024)
#define GB (1024ULL*MB)
#define UFS_VOL (8*GB)
#define UFS_END (16*MB)
#define SYSTEM_ROOM ((4*GB)-(8*MB))
#define N (sizeof(runs)/sizeof(runs[0]))
#define REQUIRE(x) do {if(!(x)) {dprintf(2,"store-transfer: guard %u errno %d\n",__LINE__,errno);return 1;}} while(0)
static uint8_t chunk[1<<20] __attribute__((aligned(4096)));
static uint8_t verify[1<<20] __attribute__((aligned(4096)));
static int exact(int fd,uint8_t *p,size_t n,int wr) {
    while(n) {
        ssize_t k=wr?write(fd,p,n):read(fd,p,n);
        if(k<0 && errno==EINTR)continue;
        if(k<=0)return 0;
        n-=k;p+=k;
    }
    return 1;
}
static int allowed(void) {
    if(!N || N>2000000 || !CAPACITY || CAPACITY>=1ULL<<43 || CAPACITY%B || (SLOT!=0 && SLOT!=1))return 0;
    uint64_t last=0,slot=SLOT*(4*GB),top=CAPACITY;
    if(OP==5)return CAPACITY==BOOT_SIZE && N==1 && runs[0].start==0 && runs[0].bytes==CAPACITY;
    if(CAPACITY!=DATA_SIZE || CAPACITY<=UFS_VOL+UFS_END+8*GB)return 0;
    if(OP==1)return N==1 && runs[0].start==slot+8*MB && runs[0].bytes==SYSTEM_SIZE && SYSTEM_SIZE>0 &&
        SYSTEM_SIZE<=SYSTEM_ROOM && !(SYSTEM_SIZE%B);
    if(OP==2)return N==1 && runs[0].start==slot && runs[0].bytes==2*B;
    if(OP!=3 && OP!=4)return 0;
    if(OP==3)top=UFS_VOL+((CAPACITY-UFS_VOL-UFS_END)/MB)*MB;
    for(size_t i=0;i<N;i++){
        struct span s=runs[i];
        if((i?s.start<=last:s.start!=(OP==3?UFS_VOL:0)) || !s.bytes || (s.start|s.bytes)%B ||
           s.start>=top || s.bytes>top-s.start)return 0;
        last=s.start+s.bytes;
    }
    return last==top;
}
#ifndef P1_FILE_TEST
static int live(int fd,int writeop) {
    int ro=-1,bs=0;uint64_t cap=0;
    struct stat st;
    if(fstat(fd,&st) || !S_ISBLK(st.st_mode) || ioctl(fd,BLKGETSIZE64,&cap) || cap!=CAPACITY ||
        ioctl(fd,BLKSSZGET,&bs) || bs!=4096 || ioctl(fd,BLKROGET,&ro) || (writeop && ro!=0))return 0;
    unsigned ma=0,mi=0;
    FILE *dev=fopen(OP==5?"/sys/class/block/sde49/dev":"/sys/class/block/sda31/dev","re");
    if(!dev || fscanf(dev,"%u:%u",&ma,&mi)!=2 || fclose(dev) || major(st.st_rdev)!=ma || minor(st.st_rdev)!=mi)return 0;
    uint64_t start=0;
    FILE *begin=fopen(OP==5?"/sys/class/block/sde49/start":"/sys/class/block/sda31/start","re");
    if(!begin || fscanf(begin,"%"SCNu64,&start)!=1 || fclose(begin) || start!=START512)return 0;
    FILE *m=fopen("/proc/self/mountinfo","re");
    if(!m)return 0;
    char *row=NULL;size_t size=0;int ok=1;
    while(getline(&row,&size,m)>=0) {
        unsigned a=0,b=0;
        if(sscanf(row,"%*u %*u %u:%u",&a,&b)!=2 || (a==ma && b==mi)){ok=0;break;}
    }
    if(ferror(m) || !feof(m))ok=0;
    free(row);fclose(m);return ok;
}
#endif
int main(int argc,char **argv) {
    REQUIRE(allowed());
    REQUIRE(argc==3 && (!strcmp(argv[1],"verify") || !strcmp(argv[1],"apply") || !strcmp(argv[1],"inspect")));
#ifdef P1_READ_ONLY
    REQUIRE(strcmp(argv[1],"apply"));
#endif
    const int writing=!strcmp(argv[1],"apply");
    int flags=(writing?O_RDWR:O_RDONLY)|O_NOFOLLOW|O_CLOEXEC;
#ifdef P1_FILE_TEST
    struct stat check;
    REQUIRE(!lstat(argv[2],&check) && S_ISREG(check.st_mode) && check.st_nlink==1 &&
        (uint64_t)check.st_size==CAPACITY && check.st_uid==getuid());
    int fd=open(argv[2],flags);
    struct stat st;REQUIRE(fd>=0 && !fstat(fd,&st) && S_ISREG(st.st_mode) && check.st_ino==st.st_ino && check.st_dev==st.st_dev);
#else
    REQUIRE(!strcmp(argv[2],SESSION) && geteuid()==0 && !access("/system/bin/twrp",X_OK));
    struct statfs fs;REQUIRE(!statfs("/tmp",&fs) && fs.f_type==0x01021994);
    int fd=open(OP==5?"/dev/block/sde49":"/dev/block/sda31",flags|O_EXCL);
    REQUIRE(fd>=0 && live(fd,writing));
#endif
    if(!strcmp(argv[1],"inspect")){
        uint64_t total=0;
        for(size_t i=0;i<N;i++) {
            REQUIRE(pread(fd,chunk,B,(off_t)runs[i].start)==(ssize_t)B);
            REQUIRE(pread(fd,chunk,B,(off_t)(runs[i].start+runs[i].bytes-B))==(ssize_t)B);
            total+=runs[i].bytes;
        }
        REQUIRE(!close(fd));
        dprintf(1,"inspected %"PRIu64" bytes in %zu ranges\n",total,(size_t)N);
        return 0;
    }
    uint64_t total=0;
    for(size_t k=0;k<N;k++){
        uint64_t pos=runs[k].start,left=runs[k].bytes;
        while(left) {
            size_t n=left<sizeof(chunk)?(size_t)left:sizeof(chunk);
            if(writing){
                REQUIRE(exact(0,chunk,n,0));
                REQUIRE(pwrite(fd,chunk,n,(off_t)pos)==(ssize_t)n);
                REQUIRE(pread(fd,verify,n,(off_t)pos)==(ssize_t)n && !memcmp(verify,chunk,n));
            } else {
                REQUIRE(pread(fd,chunk,n,(off_t)pos)==(ssize_t)n && exact(1,chunk,n,1));
            }
            total+=n;pos+=n;left-=n;
        }
    }
    if(writing){
        uint8_t end=0;
        REQUIRE(read(0,&end,1)==0 && fsync(fd)==0);
#ifndef P1_FILE_TEST
        REQUIRE(live(fd,1) && !ioctl(fd,BLKFLSBUF,0));
#endif
    }
    REQUIRE(!close(fd));
    if(writing)dprintf(1,"verified %"PRIu64" bytes\n",total);
    return 0;
}
