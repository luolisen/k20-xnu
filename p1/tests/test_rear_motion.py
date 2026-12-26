"""Run the kernel DW9763 stepper and frame feedback logic with a simulated bus."""
import sys,unittest,subprocess,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from pack_ram import S

def source():
    dev=S/'kernel/bsd/dev'
    actuator=(dev/'hakios.raphael-session-actuator.h').read_text()
    session=(dev/'hakios.raphael-rear-session.h').read_text()
    return r'''
#include <stdint.h>
#include <stdbool.h>
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "hakios.camera.h"
#define MIN(a,b) ((a)<(b)?(a):(b))
struct raphael_probe_pin { unsigned dummy; };
struct raphael_i2c_bus { unsigned dac, writes, fault, busy, verify; };
static uint64_t ticks;
static void spin_us(unsigned us) { assert(us==1000);ticks++; }
static uint64_t ios_ms(void) {return ticks;}
static unsigned raphael_preview_lock;
static void lck_mtx_lock(unsigned *v){assert(!*v);*v=1;}
static void lck_mtx_unlock(unsigned *v){assert(*v);*v=0;}
static bool raphael_session_focus_ready,raphael_session_focus_pending;
static uint64_t raphael_session_number=9;
static void say(const char *s,...){(void)s;}
enum {RAPHAEL_I2C_OK=0};
static int raphael_i2c_transfer(struct raphael_i2c_bus *bus,unsigned addr,uint8_t *tx,unsigned n,
                                uint8_t *rx,unsigned count){
    assert(addr==0xc && !raphael_preview_lock);
    if(n==1 && count==1 && tx[0]==5){
        if(bus->fault==1) return -1;
        *rx=(bus->fault==2 || (bus->fault==4 && bus->writes) || bus->busy>0);
        if(bus->busy)bus->busy--;
        return 0;
    }
    if(n==1 && count==2 && tx[0]==3){
        bus->verify++;
        if(bus->fault==5)return -1;
        rx[0]=bus->dac>>8;rx[1]=(bus->dac & 255)^(bus->fault==6);
        return 0;
    }
    assert(tx[0]==3 && n==3 && !rx && !count);
    if(bus->fault==3)return -1;
    unsigned pos=tx[1]*256+tx[2];
    assert(pos<=579 && abs((int)bus->dac-(int)pos)<=32 && pos!=bus->dac);
    bus->dac=pos;bus->writes++;bus->busy=2;
    return 0;
}
''' + actuator[actuator.index('struct raphael_actuator_state {'):actuator.index('static bool\nraphael_actuator_end(')] + '''
static struct { struct raphael_actuator_state actuator; } raphael_session_hw;
''' + session[session.index('struct raphael_focus_motion {'):session.index('static bool\nraphael_session_run(')] + r'''
static void travel(unsigned from,unsigned target,unsigned frames) {
    struct raphael_i2c_bus bus={.dac=from};
    struct raphael_actuator_state *s=&raphael_session_hw.actuator;
    *s=(struct raphael_actuator_state){.active=true,.initialized=true,.dac=from};
    struct raphael_focus_motion m={.visible=from};
    uint64_t n=5;
    raphael_session_focus_ready=true;
    raphael_focus_start(&m,target,n);
    if(from==target || target<180 || target>579) {assert(!m.moving && m.visible==from);return;}
    while(m.moving) {
        assert(m.visible==HAKIOS_CAMERA_NO_FOCUS && m.target==target && m.steps<13 && !m.effective);
        raphael_focus_start(&m,from,n);
        assert(m.target==target);
        const unsigned before=bus.writes;
        raphael_focus_poll(&m,&bus,n);
        assert(bus.dac==s->dac && bus.writes==before+1 && bus.verify==bus.writes);
        if(m.moving && !(m.steps%frames))
            assert(raphael_focus_exposure(&m,++n)==HAKIOS_CAMERA_NO_FOCUS);
    }
    assert(bus.writes==(unsigned)(abs((int)target-(int)from)+31)/32 && bus.dac==target && m.effective==n+2);
    assert(raphael_focus_exposure(&m,++n)==HAKIOS_CAMERA_NO_FOCUS);
    raphael_focus_start(&m,from,n);assert(m.target==target && !m.moving);
    assert(raphael_focus_exposure(&m,++n)==target && m.effective==0);
    assert(raphael_focus_exposure(&m,++n)==target);
    assert(raphael_session_focus_ready && s->active && !raphael_preview_lock);
    raphael_focus_poll(&m,&bus,n);
    assert(bus.dac==target && bus.verify==bus.writes);
}
static void fail(unsigned fault){
    struct raphael_i2c_bus bus={.dac=180,.fault=fault};
    struct raphael_focus_motion m={.visible=180};
    raphael_session_hw.actuator=(struct raphael_actuator_state){.active=true,.initialized=true,.dac=180};
    raphael_session_focus_ready=raphael_session_focus_pending=true;
    raphael_focus_start(&m,579,7);
    raphael_focus_poll(&m,&bus,7);
    assert(!m.moving && !m.effective && !raphael_session_hw.actuator.active && !raphael_preview_lock);
    assert(!raphael_session_focus_ready && !raphael_session_focus_pending && raphael_session_hw.actuator.dac==180);
    const unsigned w=bus.writes;
    for(unsigned k=8;k<40;k++) {
        assert(raphael_focus_exposure(&m,k)==HAKIOS_CAMERA_NO_FOCUS);
        raphael_focus_start(&m,330,k);raphael_focus_poll(&m,&bus,k);
        assert(!m.moving && bus.writes==w);
    }
}
int main(void){
    for(unsigned a=180;a<=579;a++)for(unsigned b=180;b<=579;b++)travel(a,b,1+(a+b)%6);
    travel(180,179,1);travel(579,580,1);travel(180,0xffffffffu,1);
    for(unsigned i=1;i<=6;i++)fail(i);
    for(unsigned stop=0;stop<=13;stop++) {
        struct raphael_i2c_bus b={0};
        struct raphael_actuator_state *s=&raphael_session_hw.actuator;
        *s=(struct raphael_actuator_state){.active=true,.initialized=true};
        assert(raphael_actuator_move(s,&b,180) && s->dac==180);
        struct raphael_focus_motion m={.visible=180};
        raphael_focus_start(&m,579,5);
        for(unsigned j=0;j<stop;j++)raphael_focus_poll(&m,&b,5+j);
        assert(raphael_actuator_move(s,&b,0) && !s->dac && !b.dac && b.verify==b.writes);
        assert(!raphael_actuator_move(s,&b,580));
    }
    puts("160000 pairs, 6 bus faults, 14 stop points");
}
'''

class RearMotion(unittest.TestCase):
    def test_focus(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/'motion'
            subprocess.run(['clang','-std=c11','-O1','-Wall','-Wextra','-Werror',
                '-fsanitize=address,undefined','-fno-sanitize-recover=all','-iquote',S/'kernel/bsd/sys',
                '-x','c','-','-o',exe],check=True,text=True,input=source())
            self.assertIn('160000 pairs, 6 bus faults, 14 stop points',subprocess.check_output([exe],text=True))
