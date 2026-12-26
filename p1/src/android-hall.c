/* Observe only the copy cached by the running Android driver. No activation,
 * mode change, IRQ consumption, GPIO, power, calibration or motor request. */
#include <stdint.h>
#include <stdio.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <sys/ioctl.h>
#include <fcntl.h>
#include <unistd.h>
#include <uapi/linux/akm09970.h>
_Static_assert(sizeof(struct akm09970_platform_data)==11,"unsupported layout");
_Static_assert(AKM_IOC_GET_SENSEDATA==0x800b4d71UL,"mismatched Android HAL command");
int main(void) {
    unsigned a,b;
    FILE *f=fopen("/sys/class/akm/akm09970/dev","re");
    if(!f || fscanf(f,"%u:%u",&a,&b)!=2 || fclose(f))return 1;
    int fd=open("/dev/akm09970",O_NOFOLLOW|O_CLOEXEC|O_RDONLY);
    struct stat s;
    if(fd<0 || fstat(fd,&s) || !S_ISCHR(s.st_mode) || major(s.st_rdev)!=a || minor(s.st_rdev)!=b)return 2;
    for(int i=0;i<4;i++) {
        struct akm09970_platform_data d={0};
        if(ioctl(fd,AKM_IOC_GET_SENSEDATA,&d))return 3;
        printf("%u %u %u ",d.sensor_smr,d.sensor_mode,d.sensor_state);
        for(int k=0;k<8;k++)printf("%02x",d.data[k]);
        puts("");
        usleep(20000);
    }
    return close(fd)!=0;
}
