/* Verify the actual cdev stream without retaining or exporting pictures. */
#include <errno.h>
#include <fcntl.h>
#include <mach/mach_time.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "hakios.camera.h"

int main(int argc, char **argv) {
    setvbuf(stdout,NULL,_IONBF,0);
    int probe=argc==2 && !strcmp(argv[1],"focus");
    if(argc!=1 && !probe)return 5;
    sleep(13);
    int fd = open(HAKIOS_CAMERA_DEVICE, O_RDWR);
    if (fd < 0) { printf("K20/P1 rear open error=%d\n",errno); return 1; }
    struct hakios_camera_command cmd={.command=HAKIOS_CAMERA_SENSOR,.a=1,.b=~0u};
    if(write(fd,&cmd,sizeof(cmd))!=sizeof(cmd)){printf("K20/P1 rear select error=%d\n",errno);close(fd);return 2;}
    struct hakios_camera_frame h;
    int ok=0,retries=0; uint64_t first=0,last=0,seq=0;
    mach_timebase_info_data_t tb;
    if(mach_timebase_info(&tb)!=KERN_SUCCESS||!tb.denom) {close(fd);return 3;}
    const uint32_t positions[]={212,244,212,180};
    unsigned step=0,asked=0;
    for(int i=0;i<64 && ok<60;i++) {
        ssize_t n=read(fd,&h,sizeof(h));
        if(n<0 && errno==EAGAIN && retries++<3)continue;
        if(n!=sizeof(h)){printf("K20/P1 rear read bytes=%zd error=%d\n",n,n<0?errno:0);break;}
        if(memcmp(h.magic,HAKIOS_CAMERA_MAGIC,8)||h.header_bytes!=sizeof(h)||h.sensor!=1||h.format!=1||
           h.width!=4000||h.height!=3000||h.stride!=5008||h.time<=last||h.sequence<=seq){
            printf("K20/P1 rear invalid header seq=%llu\n",h.sequence);break;
        }
        if(!ok) {first=h.time;printf("K20/P1 rear sensor=%u width=%u height=%u stride=%u format=%u\n",
                                    h.sensor,h.width,h.height,h.stride,h.format);}
        ok++;last=h.time;seq=h.sequence;
        if(probe) {
            if(h.reserved[0]!=HAKIOS_CAMERA_FOCUS_RANGE_MAGIC || h.reserved[1]!=180 ||
               h.reserved[2]!=579 || h.focus<180 || h.focus>579 || (ok==1 && h.focus!=180)) {
                printf("K20/P1 focus unavailable at frame=%d\n",ok);break;
            }
            if(step<sizeof(positions)/sizeof(*positions)) {
                if(asked && h.focus==positions[step]) {
                    printf("K20/P1 focus target=%u actual=%u frames=%u\n",positions[step],h.focus,ok-asked);
                    step++;asked=0;
                } else if(asked && ok-asked>10) {
                    printf("K20/P1 focus timeout target=%u actual=%u\n",positions[step],h.focus);break;
                } else if(!asked && ok>=5 && ok%10==5) {
                    cmd=(struct hakios_camera_command){.command=HAKIOS_CAMERA_FOCUS,.a=positions[step]};
                    if(write(fd,&cmd,sizeof(cmd))!=sizeof(cmd)){printf("K20/P1 focus error=%d\n",errno);break;}
                    asked=ok;
                }
            }
        }
    }
    int e=close(fd);
    double ms=ok>1?(double)(last-first)*tb.numer/tb.denom/1e6:0;
    printf("K20/P1 rear frames=%d retries=%d ms=%.1f fps=%.2f close=%d\n",ok,retries,ms,ms?(ok-1)*1000.0/ms:0,e);
    return ok==60 && !e && (!probe || step==sizeof(positions)/sizeof(*positions)) ? 0 : 4;
}
