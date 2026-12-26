/* Minimal Darwin PID 1 for a bounded, memory-only boot. All observations come from syscalls. */
#include "mini.h"
/* Digest only boot components already captured in the recovery set. No writes. */
static void sample_ufs(const char *name, const char *path) {
    unsigned char page[4096];
    int fd = open(path, O_RDONLY, 0);
    if (fd < 0) return;
    uint32_t crc = ~0u;
    unsigned n = 0;
    while (n < 32 && read(fd, page, sizeof(page)) == (ssize_t)sizeof(page)) {
        for (unsigned i = 0; i < sizeof(page); ++i) {
            crc ^= page[i];
            for (int j = 0; j < 8; ++j)
                crc = (crc >> 1) ^ ((0u - (crc & 1u)) & 0xedb88320u);
        }
        ++n;
    }
    close(fd);
    printf("K20/P1 UFS %s bytes=%u crc32=%08x\n", name, n * 4096u, ~crc);
}
int main(int argc, char **argv, char **envp) {
    int con = open("/dev/console", O_RDWR, 0);
    if (con >= 0) {
        for (int i = 0; i < 3; i++) if (i != con) dup2(con, i);
    }
    printf("K20/P1 init pid=%d uid=%d console=%d\n", getpid(), getuid(), con);
    char buf[256] = {0};
    size_t n = sizeof(buf) - 1;
    int rc = sysctlbyname("kern.osrelease", buf, &n, 0, 0);
    printf("K20/P1 kern.osrelease rc=%d value=%s\n", rc, buf);
    int cpus=0;
    n = sizeof(cpus);
    rc = sysctlbyname("hw.ncpu", &cpus, &n, 0, 0);
    printf("K20/P1 hw.ncpu rc=%d value=%d\n", rc, cpus);
    int fd = open("/p1-sentinel", O_RDONLY, 0);
    char data[16] = {0};
    int size = fd >= 0 ? (int)read(fd, data, sizeof(data)) : -1;
    if (fd >= 0) close(fd);
    printf("K20/P1 APFS read=%d match=%d\n", size, size == 8 && !memcmp(data,"raphael\n",8));
    sample_ufs("recovery", "/dev/rufs_recovery");
    sample_ufs("dtbo", "/dev/rufs_dtbo");
    sample_ufs("boot", "/dev/rufs_boot");
    int status=-1;
    pid_t child=fork();
    if(child==0) {
        char *a[]={"/sbin/p1-child","one","two",0};
        char *e[]={"MODE=ram",0};
        execve(a[0],a,e);
        _exit(127);
    }
    pid_t got=child > 0 ? wait4(child,&status,0,0) : -1;
    printf("K20/P1 child=%d wait=%d exit=%d\n",child,got,status >> 8);
    for (unsigned t=0;;t++) {
        if (t % 5 == 0) printf("K20/P1 heartbeat=%u\n",t);
        usleep(500000); usleep(500000);
    }
}
