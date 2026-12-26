/* The kernel cancels scripted fingers as soon as real hardware is used.
 * Check the same latch directly before every test-only application switch. */
#include <stdio.h>
#include <unistd.h>
#include <string.h>
#include <sys/types.h>
#include <sys/sysctl.h>
int main(int argc, char **argv) {
    int taken=-1;
    size_t len=sizeof(taken);
    if(argc!=3 || strcmp(argv[1],"open") ||
       (strcmp(argv[2],"camera://") && strcmp(argv[2],"prefs:root=DISPLAY")))return 2;
    if(sysctlbyname("kern.hakios.p1_ui_taken",&taken,&len,NULL,0)||len!=sizeof(taken)||taken!=0) {
        fprintf(stderr,"p1ui-owner: skipped request, ownership=%d\n",taken);
        return 3;
    }
    fprintf(stderr,"p1ui-owner: allowed request camera=%d\n",!strcmp(argv[2],"camera://"));
    execl("/redwood/bin/battery_test","/redwood/bin/battery_test","open",argv[2],(char *)0);
    return 4;
}
