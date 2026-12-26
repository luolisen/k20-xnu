/* Compile with the actual production RX handler and selector. Simulated
 * signals and frame contents are confined to this host test. */
#include <errno.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <assert.h>
#define ETH_ALEN 6
#define ELEMENTS_MOST @SIZE@
#define HEARD_MOST 4
#define bzero(p,n) memset(p,0,n)
static unsigned locks, scans, scenario, available, order, counter;
static void lx_os_lock(void){assert(locks==0);locks++;}
static void lx_os_unlock(void){assert(locks==1);locks--;}
static unsigned long long lx_os_nanoseconds(void){return ++counter;}
static bool is_zero_ether_addr(const uint8_t *p){static uint8_t zero[6];return !memcmp(p,zero,6);}
static void lx_tell(const char *fmt,...) {assert(fmt);}
@STRUCTS@
struct hakios_sta_join {uint8_t ssid[32],ssid_length,bssid[6];};
struct lx_radio {
    bool p1_trace,restarting,selecting;
    unsigned restart_generation,heard_count,heard_lost,p1_target_beacons;
    uint8_t want[32],want_length,want_bssid[6];
    struct lx_target target;
    struct lx_heard heard[HEARD_MOST];
    void *sta;
    int8_t signal;
};
@METHODS@
static void beacon(struct lx_radio *r,unsigned ap,int dbm,bool old) {
    uint8_t b[44]={0x80};
    b[16]=2;b[21]=ap;b[32]=100;b[34]=ap;
    b[36]=0;b[37]=3;b[38]='n';b[39]=0;b[40]=ap==3?'z':'x';
    b[41]=3;b[42]=1;b[43]=ap;
    (old?old_heard:heard)(r,b,sizeof b,ap==1?2412:5240,dbm);
}
static void pair(struct lx_radio *r,unsigned mask) {
    for (unsigned j=0;j<2;j++){
        unsigned i=j^order;
        if(mask&(1u<<i))beacon(r,i+1,i?-42:-66,false);
    }
    beacon(r,3,-20,false);
}
static int station_scan(struct lx_radio *r,const uint8_t *name,unsigned len,bool quiet,const void *what) {
    assert(!locks && r->selecting && len==3 && !memcmp(name,"n\0x",3) && !quiet && !what);
    r->heard_count=0;
    scans++;
    if (scans>=available)pair(r,scenario&3);
    if (scenario&4)r->restart_generation++;
    if (scenario&8)r->restarting=true;
    return 0;
}
@SELECT@
int main(void) {
    struct lx_radio old={.want={'n',0,'x'},.want_length=3};
    beacon(&old,1,-66,true);
    assert(old.target.found && old.target.address[5]==1);
    beacon(&old,2,-42,true);
    assert(old.target.address[5]==2); /* late reply replaced an already selected AP */
    unsigned count=0;
    for(unsigned fixed=0;fixed<4;fixed++)for(order=0;order<2;order++)
    for(unsigned cache=0;cache<=3;cache++)for(scenario=0;scenario<16;scenario++)
    for(available=1;available<=4;available++) {
        struct lx_radio r={.restart_generation=7,.p1_trace=true};
        struct hakios_sta_join req={.ssid={'n',0,'x'},.ssid_length=3};
        if(fixed){req.bssid[0]=2;req.bssid[5]=fixed;}
        scans=0; pair(&r,cache);assert(!r.target.found);
        unsigned mask=fixed?(1u<<(fixed-1)):3u;
        unsigned pick=cache&mask;
        bool stale=!pick && (scenario&12);
        if (!pick && !stale && available<=3)pick=scenario&3&mask;
        int rc=station_select(&r,&req,7);
        assert(rc==(stale?ECONNRESET:0) && !locks && !r.selecting);
        assert(scans==(cache&mask?0:stale?1:pick?available:3));
        assert(r.target.found==!!pick);
        if(pick){
            unsigned want=(pick&2)?2:1;
            assert(r.target.address[5]==want && r.target.capability==want &&
                r.target.elements[7]==want && r.target.frequency==(want==1?2412:5240));
        }
        struct lx_target snapshot=r.target;
        beacon(&r,2,-9,false);beacon(&r,1,-5,false);
        assert(!memcmp(&snapshot,&r.target,sizeof snapshot));
        if(pick){
            r.sta=&r;
            beacon(&r,r.target.address[5],-71,false);
            assert(r.signal==-71 && r.p1_target_beacons==1 && !memcmp(&snapshot,&r.target,sizeof snapshot));
        }
        count++;
    }
    printf("%u\n",count);
}
