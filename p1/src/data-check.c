/* Run only on the explicitly selected journaled data volume. Inspect
 * the mounted root and private test files, never a raw device. */
#include <sys/types.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/sysctl.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define TOTAL ((2u<<20)+37u)
static uint8_t block[65536],readback[65536];
static const char *probe="/private/var/tmp/p1-hfsx";
static const char *base;
static int bus;
static uint64_t sectors=131072;
#define REQUIRE(ok,where) do {if (!(ok)){printf("K20/P1 data failure step=%s errno=%d\n",where,errno);return 1;}} while(0)

static int mount_lab(void) {
    struct {
        const char *fspec;
        uint32_t uid,gid;
        uint16_t mask,pad;
        uint32_t encoding;
        int tz[2];
        int flags,buffer,jflags,disable;
    } args={.fspec="/dev/md2"};
    return mount("hfs",probe,0,&args);
}
static int filesystem(void) {
    struct statfs fs={0};
    REQUIRE(!statfs(base,&fs),"statfs");
    REQUIRE(!strcmp(fs.f_fstypename,"hfs")&&!strcmp(fs.f_mntfromname,bus?"/dev/ufs_darwin_data":"/dev/md2")&&
        fs.f_bsize==4096 && fs.f_blocks==sectors &&
        !(fs.f_flags&MNT_RDONLY)&&((fs.f_flags&MNT_JOURNALED)!=0),"mounted-device");
    printf("K20/P1 data fs=hfs md=%d block=%u blocks=%llu free=%llu journal=1\n",
        bus?0:2,fs.f_bsize,(unsigned long long)fs.f_blocks,(unsigned long long)fs.f_bfree);
    return 0;
}
static int pattern(unsigned generation,int writing) {
    char path[256],tmp[256];
    REQUIRE(snprintf(path,sizeof(path),"%s/.K20-P1-%u",base,generation)>0,"name");
    REQUIRE(snprintf(tmp,sizeof(tmp),"%s.partial",path)>0,"temporary");
    int fd=open(writing?tmp:path,(writing?(O_WRONLY|O_CREAT|O_EXCL):O_RDONLY)|O_NOFOLLOW,0600);
    REQUIRE(fd>=0,"open");
    struct stat st={0};
    REQUIRE(!fstat(fd,&st)&&S_ISREG(st.st_mode)&&st.st_nlink==1&&st.st_uid==0&&
            (st.st_mode&0777)==0600&&st.st_size==(writing?0:TOTAL),"metadata");
    uint32_t state=0x8123654u^generation;
    for(unsigned off=0;off<TOTAL;) {
        unsigned n=TOTAL-off;
        if(n>sizeof(block))n=sizeof(block);
        for(unsigned k=0;k<n;k++) {
            state=1664525u*state+1013904223u;
            block[k]=(uint8_t)(state>>24);
        }
        if(writing) {REQUIRE(write(fd,block,n)==(ssize_t)n,"write");}
        else {REQUIRE(read(fd,readback,n)==(ssize_t)n&&!memcmp(block,readback,n),"verify");}
        off+=n;
    }
    if(writing) {REQUIRE(fsync(fd)==0,"fsync");}
    REQUIRE(!close(fd),"close");
    if(writing) {
        REQUIRE(lstat(path,&st)<0&&errno==ENOENT,"destination");
        REQUIRE(rename(tmp,path)==0,"rename");
    }
    return 0;
}
static int count_boot(void) {
    const char *mark="/private/var/.K20-P1-boots",*tmp="/private/var/.K20-P1-boots.tmp";
    uint64_t value[2]={0,~0ULL},val=0;
    struct stat st;
    int fd=open(mark,O_RDONLY|O_NOFOLLOW);
    if(fd>=0) {
        REQUIRE(!fstat(fd,&st)&&S_ISREG(st.st_mode)&&st.st_nlink==1&&st.st_uid==0&&
            (st.st_mode&0777)==0600&&st.st_size==sizeof(value),"marker-stat");
        REQUIRE(read(fd,value,sizeof(value))==sizeof(value)&&!close(fd),"marker-read");
        REQUIRE(value[0]>0 && value[0]<10000000 && value[1]==~value[0],"marker-pair");
        val=value[0];
        REQUIRE(!pattern(1,0),"stored-pattern");
    }else {
        REQUIRE(errno==ENOENT,"marker-open");
        if(!lstat("/private/var/.K20-P1-1",&st)) {
            REQUIRE(!pattern(1,0),"existing-pattern");
        }else {
            REQUIRE(errno==ENOENT && !pattern(1,1) && !pattern(1,0),"first-pattern");
        }
    }
    if(!lstat(tmp,&st)) {
        REQUIRE(S_ISREG(st.st_mode) && st.st_nlink==1 && st.st_uid==0 &&
            (st.st_mode&0777)==0600 && st.st_size<=sizeof(value) && unlink(tmp)==0,"stale-marker");
    }else REQUIRE(errno==ENOENT,"marker-temp");
    value[0]=val+1;value[1]=~value[0];
    fd=open(tmp,O_CREAT|O_WRONLY|O_EXCL|O_NOFOLLOW,0600);
    REQUIRE(fd>=0 && write(fd,value,sizeof(value))==sizeof(value) && !fsync(fd) && !close(fd),"marker-commit");
    REQUIRE(!rename(tmp,mark),"marker-rename");
    sync();
    uint64_t got[2];
    fd=open(mark,O_RDONLY|O_NOFOLLOW);
    REQUIRE(fd>=0 && read(fd,got,sizeof(got))==sizeof(got) && !close(fd) && !memcmp(value,got,sizeof(got)),"marker-reread");
    printf("K20/P1 store PASS prior=%llu boot=%llu bytes=%u fsync=1\n",
        (unsigned long long)val,(unsigned long long)value[0],TOTAL);
    return 0;
}
int main(void) {
    setbuf(stdout,NULL);
    char args[1024]={0};size_t length=sizeof(args)-1;
    REQUIRE(!sysctlbyname("kern.bootargs",args,&length,NULL,0),"args");
    int trial=strstr(args," p1_bus=4 ")!=NULL;
    int disk=trial || strstr(args," p1_bus=3 ")!=NULL;
    REQUIRE(strstr(args,disk?" p1_md=0 ":" p1_md=1 ")!=NULL,"opt-in");
    const char *num=strstr(args," p1_gen=");
    REQUIRE(disk || (num && num[8]>='0' && num[8]<='9'),"generation");
    char *end;
    unsigned long g=disk?0:strtoul(num+8,&end,10);
    REQUIRE(disk || (!(*end&&*end!=' ')&&g<99999),"number");
    bus=strstr(args," p1_bus=1 ")!=NULL;
    if(disk || strstr(args," p1_bus=2 ")) {
        bus=disk?3:2;
        const char *sz=strstr(args," p1_sectors=");
        REQUIRE(sz && sz[12]>='0' && sz[12]<='9',"sectors-arg");
        sectors=strtoull(sz+12,&end,10);
        REQUIRE(!(*end&&*end!=' ')&&(trial?sectors==(512ull<<8):sectors>=(8ull<<18))&&sectors<(1ull<<32)&&(sectors&255)==0,"sector-count");
    }
    if(bus) REQUIRE(strstr(args," var_hfs=ufs_darwin_data") && strstr(args," ufs_write=0 ") &&
                    access("/dev/md2",F_OK)<0 && errno==ENOENT,"bus-isolation");
    int real=bus || strstr(args," var_hfs=md2")!=NULL;
    base=real?"/private/var":probe;
    if(!real) {
        REQUIRE(mkdir(probe,0700)==0,"mkdir");
        REQUIRE(!mount_lab(),"mount");
    }
    REQUIRE(!filesystem(),"identity");
    if(disk)return count_boot();
    if(g) {REQUIRE(!pattern((unsigned)g,0),"previous");}
    REQUIRE(!pattern((unsigned)g+1,1),"commit");
    REQUIRE(!pattern((unsigned)g+1,0),"immediate-read");
    if(!real) {
        REQUIRE(!unmount(probe,0),"unmount");
        REQUIRE(!mount_lab(),"remount");
        REQUIRE(!filesystem()&&!pattern((unsigned)g+1,0),"after-remount");
        REQUIRE(!unmount(probe,0),"final-unmount");
        REQUIRE(!rmdir(probe),"rmdir");
    }
    printf("K20/P1 data PASS var=%d previous=%lu next=%lu bytes=%u fsync=1 remount=%d\n",real,g,g+1,TOTAL,!real);
    return 0;
}
