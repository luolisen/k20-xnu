/* Time the start of the existing preview test, including one exec.
 * No privileged API. No user-supplied URL or application name. */
#include <mach/mach_time.h>
#include <stdio.h>
#include <unistd.h>
#include <string.h>
#include <sys/sysctl.h>
int main(int argc,char **argv) {
    char key[2048]={0};
    size_t n=sizeof(key)-1;
    if(argc!=2 || (strcmp(argv[1],"open") && strcmp(argv[1],"close")) ||
       sysctlbyname("kern.bootargs",key,&n,NULL,0) || !n || n>=sizeof(key))return 2;
    unsigned ok=0;
    for(char *s=strtok(key," ");s;s=strtok(NULL," ")) {
        if(!strncmp(s,"p1_bus=",7) || !strncmp(s,"var_hfs=",8) || !strncmp(s,"loader_return_after=",20))return 2;
        if(!strcmp(s,"ufs_write=0"))ok|=1;
        if(!strcmp(s,"touch_lat=1"))ok|=2;
        if(!strcmp(s,"cam=5"))ok|=4;
        if(!strcmp(s,"cam_session=1"))ok|=8;
    }
    mach_timebase_info_data_t tb={0};
    if(ok!=15 || mach_timebase_info(&tb)!=KERN_SUCCESS || !tb.denom)return 2;
    const char *url=!strcmp(argv[1],"open")?"camera://":"prefs:root=DISPLAY";
    unsigned long long t=(unsigned long long)(((__uint128_t)mach_absolute_time()*tb.numer)/tb.denom/1000);
    printf("p1camclock: %s us=%llu\n",argv[1],t);
    if(fflush(stdout))return 3;
    execl("/redwood/bin/battery_test","/redwood/bin/battery_test","open",url,(char *)0);
    return 4;
}
