/* Host harness. All I/O is simulated. Calibration and Hall vectors arrive
 * on stdin from the verified device captures, never in output or fixtures. */
#include <stdint.h>
#include <stdio.h>
#include <stdbool.h>
#include <assert.h>
#include <string.h>
#include "../src/p1-position.h"
#include "../src/p1-travel.h"
#include "../src/p1-front-position.h"
static unsigned p1_camera_cycle=1;
struct raphael_probe_pin { unsigned base,cfg; };
static struct {bool up,ready,fault,dirty;struct raphael_probe_pin gpio[5];} raphael_motor;
struct p1_hall {struct raphael_probe_pin pin[4];};
static struct p1_travel {bool top,preview;struct {bool endpoint,restored,off,requested;} leg[2];struct p1_curve curve;} p1_camera_travel;
static bool leaving,locked,profile,fail_open,fail_convert,fail_close,drdy,gate;
static unsigned opens,closes,conversions;static uint64_t now;
static int16_t axes[3];static uint8_t raw[78];
static bool PE_parse_boot_argn(const char *s,uint32_t *v,size_t n){assert(!strcmp(s,"p1_camdiag")&&n==4);*v=1;return true;}
static void hakios_p1_se4_enter(void){assert(!locked);locked=true;}
static void hakios_p1_se4_leave(void){assert(locked);locked=false;}
static bool p1_hall_open(struct p1_hall *h){assert(locked);opens++;h->pin[1].base=200;return !fail_open;}
static bool p1_hall_mode(struct p1_hall *h,bool up){assert(locked&&h);(void)up;return true;}
static bool p1_hall_close(struct p1_hall *h){assert(locked&&h);closes++;return !fail_close;}
static bool p1_hall_convert(struct p1_hall *h,int16_t *out){
    assert(locked&&h&&drdy);memcpy(out,axes,sizeof(axes));conversions++;return !fail_convert;}
static bool ml_get_interrupts_enabled(void){return true;}
static bool p1_watch_get(void){return false;}
static bool p1_limit_get(void){return false;}
static bool p1_front_profile(void){return profile;}
static bool p1_lift_electrical_idle(void){return !gate;}
static uint64_t ios_ms(void){return now;}
static unsigned rd(unsigned addr){return addr==204?!drdy:(addr%16==4 && gate?2:0);}
static const uint8_t *hakios_wifi_file(const char *s,uint64_t *n){assert(!strcmp(s,"raphael-press.bin"));*n=78;return raw;}
#define say(...) ((void)0)
#include "../src/p1-front-watch.inc"
static void edge(void){
    drdy=false;now++;p1_front_watch_poll();assert(!locked);
    drdy=true;now+=9;p1_front_watch_poll();assert(!locked);
}
int main(void){
    uint8_t cal[78];
    assert(fread(cal,1,sizeof(cal),stdin)==sizeof(cal)&&p1_curve_read(&p1_camera_travel.curve,cal,78));
    assert(fread(raw,1,78,stdin)==78);
    raphael_motor.ready=raphael_motor.up=true;
    raphael_motor.gpio[2].base=16;raphael_motor.gpio[4].base=32;
    p1_camera_travel.preview=p1_camera_travel.top=true;
    p1_camera_travel.leg[0].off=p1_camera_travel.leg[0].restored=p1_camera_travel.leg[0].endpoint=true;
    p1_front_watch_begin();assert(!opens);profile=true;
    raw[58]^=1;p1_front_watch_begin();assert(!opens);raw[58]^=1;
    gate=true;p1_front_watch_begin();assert(!opens);gate=false;
    raphael_motor.dirty=true;p1_front_watch_begin();assert(!opens);raphael_motor.dirty=false;
    p1_camera_travel.leg[1].requested=true;p1_front_watch_begin();assert(!opens);p1_camera_travel.leg[1].requested=false;
    fail_open=true;p1_front_watch_begin();assert(opens==1&&closes==1&&!locked&&!p1_front_watch.active);fail_open=false;
    drdy=true; /* already low: can never be accepted as a fresh edge */
    p1_front_watch_begin();assert(opens==2&&p1_front_watch.active&&!p1_front_watch.armed&&!locked);
    drdy=true;p1_front_watch_poll();assert(!conversions);
    for(unsigned i=0;i<8;i++){
        assert(fread(axes,2,3,stdin)==3);edge();
        assert(p1_front_watch.armed==(i==7)&&!p1_front_watch.hits);
        p1_front_watch_poll();assert(conversions==i+1);
    }
    assert(fread(axes,2,3,stdin)==3);edge();
    assert(p1_front_watch.hits==1&&p1_front_watch.samples==9);
    p1_front_watch_end();p1_front_watch_end();
    assert(!p1_front_watch.armed&&p1_front_watch.restored&&closes==2&&!locked);
    p1_front_watch_begin();fail_convert=true;edge();fail_convert=false;
    assert(p1_front_watch.failed&&p1_front_watch.restored&&closes==3);
    p1_front_watch_begin();now+=101;p1_front_watch_poll();assert(p1_front_watch.failed&&closes==4);
    p1_front_watch_begin();p1_camera_cycle++;edge();assert(p1_front_watch.failed&&closes==5);
    p1_front_watch_begin();gate=true;edge();gate=false;assert(p1_front_watch.failed&&closes==6);
    p1_front_watch_begin();fail_close=true;p1_front_watch_end();
    assert(!p1_front_watch.restored&&opens==closes&&!locked&&!p1_front_watch.armed);
    fail_close=false;drdy=false;unsigned prior=conversions;
    p1_front_watch_begin();assert(p1_front_watch.edge&&p1_front_watch.high==1);
    now+=12;drdy=true;p1_front_watch_poll();
    assert(conversions==prior+1&&p1_front_watch.samples==1&&p1_front_watch.low==1);
    p1_front_watch_poll();assert(conversions==prior+1);
    p1_front_watch_end();assert(p1_front_watch.restored&&opens==closes&&!locked);
    return 0;
}
