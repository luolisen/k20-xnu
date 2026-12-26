/* Disposable native client. No location simulation, authorization request,
 * UI, external service, file output or coordinate logging. */
#import <Foundation/Foundation.h>
#import <CoreLocation/CoreLocation.h>
#include <sys/sysctl.h>
#include <sys/time.h>
#include <unistd.h>
#include <errno.h>
#include <math.h>
#include "p1-gnss.h"

static bool profile(void) {
    char args[1024]={0};size_t n=sizeof(args);
    if (getuid() || sysctlbyname("kern.bootargs",args,&n,NULL,0) || !n || n>=sizeof(args))return false;
    static const char *want[]={"ufs_write=0","p1_gnss=2","modem=0","p1_slpi=10","p1_meas=1","p1_xtra=1","p1_rmtfs=1"};
    unsigned mask=0;
    for(char *ctx=NULL,*p=strtok_r(args," ",&ctx);p;p=strtok_r(NULL," ",&ctx)) {
        if (!strncmp(p,"p1_bus=",7) || !strncmp(p,"p1_wan=",7) || !strncmp(p,"p1_rf=",6) ||
            !strncmp(p,"var_hfs=",8) || !strncmp(p,"torch=",6) || !strncmp(p,"haptic=",7))return false;
        for(unsigned i=0;i<sizeof(want)/sizeof(*want);i++) {
            size_t key=(size_t)(strchr(want[i],'=')-want[i])+1;
            if(strncmp(p,want[i],key))continue;
            if(strcmp(p,want[i]) || (mask&(1u<<i)))return false;
            mask|=1u<<i;
        }
    }
    return mask==((1u<<(sizeof(want)/sizeof(*want)))-1);
}

static bool convert(const struct p1_gnss_sample *s) {
    struct timeval now;
    if (gettimeofday(&now,NULL) || !p1_gnss_position(s,(uint64_t)now.tv_sec*1000+now.tv_usec/1000))return false;
    double latitude=0,longitude=0;float quality=0;
    memcpy(&latitude,&s->lat_bits,sizeof(latitude));
    memcpy(&longitude,&s->lon_bits,sizeof(longitude));
    memcpy(&quality,&s->accuracy,sizeof(quality));
    CLLocationCoordinate2D pos=CLLocationCoordinate2DMake(latitude,longitude);
    if(!CLLocationCoordinate2DIsValid(pos) || !isfinite(quality) || quality<=0)return false;
    NSDate *ts=[NSDate dateWithTimeIntervalSince1970:(double)s->utc_ms/1000.0];
    CLLocation *value=[[CLLocation alloc] initWithCoordinate:pos altitude:0
        horizontalAccuracy:quality verticalAccuracy:-1 timestamp:ts];
    return value && value.coordinate.latitude==latitude && value.coordinate.longitude==longitude &&
        value.horizontalAccuracy==quality && [value.timestamp isEqualToDate:ts];
}

int main(void) {
    if (!profile())return 1;
    setvbuf(stdout,NULL,_IONBF,0);
    puts("P1reader: begin=1 abi=1 requests=0");
    /* Never request authorization or a simulated location. A blocking XPC
     * reply must not prevent the independent modem reader from consuming. */
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0),^{
        @autoreleasepool {
            BOOL services=CLLocationManager.locationServicesEnabled;
            printf("P1reader: services=%d queried=1\n",!!services);
        }
    });
    uint32_t last=0,objects=0,received=0,missed=0,rejected=0,waits=0,tracked=0,observed=0;
    uint64_t prevUTC=0;
    for(;;)@autoreleasepool {
        struct p1_gnss_sample s={0};size_t n=sizeof(s);
        if (sysctlbyname("kern.p1_gnss",&s,&n,NULL,0)) {
            int e=errno;
            if (e!=EAGAIN) {printf("P1reader: error=%d\n",e);return 2;}
            if (++waits==1 || !(waits%120))printf("P1reader: waiting=%u seen=%u\n",waits,received);
        } else if(n!=sizeof(s) || s.version!=P1_GNSS_VERSION || s.engine!=1 || !s.sequence || s.sequence<last ||
                  s.tracking>s.visible || s.signal>s.visible || s.fresh>s.observations ||
                  (!s.valid&&(s.utc_ms || s.lat_bits || s.lon_bits || s.accuracy))) {
            puts("P1reader: malformed=1");return 3;
        } else if(s.sequence!=last) {
            missed+=s.sequence-last-1;last=s.sequence;received++;
            if(s.valid) {
                if (s.utc_ms>prevUTC && convert(&s)) {objects++;prevUTC=s.utc_ms;}
                else rejected++;
            }
            if(received<=3 || received%30==0 || s.valid || s.tracking!=tracked || (!observed && s.fresh))
                printf("P1reader: sample=%u sequence=%u missed=%u reports=%u lists=%u tracking=%u signal=%u entries=%u fresh=%u peak10=%u fixes=%u valid=%u objects=%u rejected=%u clock_rejects=%u\n",
                    received,last,missed,s.reports,s.lists,s.tracking,s.signal,s.observations,s.fresh,s.peak10,
                    s.fixes,s.valid,objects,rejected,s.clock_rejects);
            tracked=s.tracking;observed=s.fresh;
        }
        usleep(250000);
    }
}
