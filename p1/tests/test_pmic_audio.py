"""Exercise real driver branches in a host harness. Never accesses the phone."""
import os,subprocess,tempfile,unittest
from pathlib import Path
DEV=Path(os.environ.get('K20_WORK','/Volumes/ExStorage/k20-xnu-p1'))/'src/raphael/kernel/bsd/dev'
def exercise(body):
    with tempfile.TemporaryDirectory() as d:
        out=Path(d)/'probe'
        subprocess.run(['clang','-std=c11','-fsanitize=address,undefined','-Wall','-Werror','-x','c','-','-o',out],
            input=('#include <stdbool.h>\n#include <stdint.h>\n#include <assert.h>\n'+body).encode(),check=True)
        subprocess.run([out],check=True)
class DeviceState(unittest.TestCase):
    def test_charge(self):
        c=(DEV/'hakios.battery.c').read_text()
        impl=c[c.index('static int\np1_charge_status'):c.index('static void\np1_sample_charge')]
        exercise(impl+'''
int main(void){
    /* Captured at the end of charge, with a cable and 99% SOC. */
    assert(p1_charge_status(1,1,0x95,0x45,0,99)==4);
    for(int i=0;i<256;i++) {
        int mode=i&7;
        int expect=mode>=1 && mode<=4?1:mode==5?4:3;
        assert(p1_charge_status(1,1,0x11,i,0,57)==expect);
        assert(p1_charge_status(1,1,0x09,i,0,57)==expect);
        assert(p1_charge_status(0,1,0x11,i,0,65)==2);
        assert(p1_charge_status(1,0,0x11,i,0,65)==3);
        assert(p1_charge_status(1,1,0x10,i,0,65)==3);
        assert(p1_charge_status(1,1,0x01,i,0,65)==3);
        assert(p1_charge_status(1,1,0x11,i,0x08,65)==3);
        assert(p1_charge_status(1,1,0x11,i,0x04,65)==3);
    }
    assert(p1_charge_status(1,1,0x11,0,0,100)==4);
    assert(p1_charge_status(1,1,0x11,5,0x20,99)==3);
}
''')
    def test_engagement(self):
        c=(DEV/'hakios.raphael-tfa.h').read_text()
        impl=c[c.index('static bool rtfa_start_amp'):c.index('static bool rtfa_healthy')]
        exercise('''
static bool rtfa_prepared=true,rtfa_on;
static uint16_t status_bits;
static int ready_after,reads,failed_read,reset;
static bool rtfa_update(int reg,int mask,int val){assert(!reg&&mask==9&&val==8);return true;}
static void rtfa_shutdown(void){rtfa_on=false;reset++;}
static void sleep_ms(unsigned n){assert(n==2||n==20);}
static bool rtfa_get(int reg,uint16_t *out){
    if (failed_read==reg)return false;
    *out=reg==0x11 && ++reads>=ready_after?status_bits:0;
    return true;
}
static void say(const char *s,...){(void)s;}
'''+impl+'''
int main(void){
    status_bits=0xe2c0;ready_after=4;
    assert(rtfa_start_amp()&&rtfa_on&&reads==4&&!reset);
    for(int i=0;i<3;i++){
        status_bits=0xe2c0 ^ (i==0?0x2000:i==1?0x4000:0x80);
        reads=0;reset=0;assert(!rtfa_start_amp()&&reset==1&&!rtfa_on&&reads==20);
    }
    status_bits=0xe2c0;
    for(failed_read=0x11;failed_read<=0x14;failed_read+=3){
        reset=0;assert(!rtfa_start_amp()&&reset==1&&!rtfa_on);
    }
}
''')
