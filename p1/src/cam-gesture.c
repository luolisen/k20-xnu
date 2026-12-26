/* Dedicated RAM diagnostic. Only two finger spans and focus taps in the
 * centre of a live Camera preview. No shutter, capture or framebuffer API. */
#include <CoreFoundation/CoreFoundation.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <notify.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "hakios.input.h"
static int token=-1,answer=-1;
static CFStringRef (*frontmost)(void);
static int camera_ready(void) {
    int changed=0;
    if (notify_check(token,&changed)!=NOTIFY_STATUS_OK) return 0;
    for (unsigned i=0;i<30;i++) {
        usleep(50000);
        if (notify_check(token,&changed)!=NOTIFY_STATUS_OK) return 0;
        if (changed) {
            CFStringRef bid=frontmost?frontmost():NULL;
            int api_ok=bid && CFEqual(bid,CFSTR("com.apple.camera"));
            if (bid) CFRelease(bid);
            int ok=0;
            if (notify_check(answer,&changed)==NOTIFY_STATUS_OK &&
                notify_post("kg.edu.alan.k20.camera.query")==NOTIFY_STATUS_OK) {
                for (int n=0;n<25;n++) {
                    usleep(20000);
                    if (notify_check(answer,&changed)!=NOTIFY_STATUS_OK)break;
                    if (changed){ok=1;break;}
                }
            }
            printf("P1 gesture gate preview=1 frontmost=%d sbs=%d\n",ok,api_ok);
            return ok;
        }
    }
    printf("P1 gesture gate preview=0\n");
    return 0;
}
static int put(int fd,unsigned type,int radius,int pair) {
    struct hakios_touch t[2]={
        {.finger=0,.type=type,.x=32768-radius,.y=26214},
        {.finger=1,.type=type,.x=32768+radius,.y=26214}
    };
    size_t n=(pair?2:1)*sizeof(*t);
    return write(fd,t,n)==(ssize_t)n;
}
static int gesture(int fd,int id,int a,int b) {
    if (!camera_ready())return 0;
    int pair=a!=b, at=a;
    printf("P1 gesture begin id=%d fingers=%d\n",id,pair?2:1);
    int ok=put(fd,HAKIOS_TOUCH_DOWN,a,pair);
    usleep(60000);
    if (pair) {
        for (int i=1;ok && i<=70;i++) {
            at=a+(b-a)*i/70;
            ok=put(fd,HAKIOS_TOUCH_MOVE,at,1);
            usleep(12000);
        }
        usleep(80000);
    }
    if (!put(fd,HAKIOS_TOUCH_UP,at,pair))ok=0;
    printf("P1 gesture end id=%d sent=%d\n",id,ok);
    return ok;
}
int main(void) {
    setvbuf(stdout,NULL,_IONBF,0);
    void *sbs=dlopen("/System/Library/PrivateFrameworks/SpringBoardServices.framework/SpringBoardServices",RTLD_NOW);
    frontmost=sbs?dlsym(sbs,"SBSCopyFrontmostApplicationDisplayIdentifier"):NULL;
    int fd=open(HAKIOS_TOUCH_DEVICE,O_WRONLY);
    if (fd<0 || notify_register_check("kg.edu.alan.k20.camera.confirmed",&answer)!=NOTIFY_STATUS_OK ||
        notify_register_check("kg.edu.alan.k20.preview.active",&token)!=NOTIFY_STATUS_OK) {
        printf("P1 gesture refused front_api=%d touch=%d notify=%d\n",!!frontmost,fd>=0,token>=0);
        if(fd>=0)close(fd);
        return 2;
    }
    /* Use the same points and gate in both profiles. Only the gaps change.
     * End each burst with ample time for the lens to settle. */
#ifdef P1_GESTURE_BURST
    printf("P1 gesture timing=burst\n");
    const unsigned pre=1, zoomed=1;
#else
    printf("P1 gesture timing=normal\n");
    const unsigned pre=9, zoomed=7;
#endif
    int ok=gesture(fd,1,7800,7800);
    /* Repeat the tap at two independent points before the first pinch.
     * Keep the original post-pinch sequence for direct comparison. */
    if(ok){sleep(pre);ok=gesture(fd,8,-9000,-9000);}
    if(ok){sleep(pre);ok=gesture(fd,9,11500,11500);}
    if(ok){sleep(7);ok=gesture(fd,2,5800,16700);}
    if(ok){sleep(4);ok=gesture(fd,3,-8200,-8200);}
    if(ok){sleep(zoomed);ok=gesture(fd,5,-12100,-12100);}
    if(ok){sleep(7);ok=gesture(fd,4,16700,3900);}
    if(ok){sleep(6);ok=gesture(fd,6,9600,9600);}
    if(ok){sleep(7);ok=gesture(fd,7,-10800,-10800);}
    notify_cancel(answer);
    notify_cancel(token);
    close(fd);
    printf("P1 gesture sequence sent=%d\n",ok);
    return ok?0:1;
}
