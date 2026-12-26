"""Execute the same RAW estimator, lens state machine and sparse shadow code as the device."""
import sys,subprocess,unittest,tempfile
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
from pack_ram import S
import camera_dark as shadow

def run_test():
    src=S/'userland/src'
    d=(src/'camera_device.c').read_text()
    clock=d[d.index('static double\ncamera_interval_ms('):d.index('/* ---- CoreMedia')]
    lens=d[d.index('enum { AF_WATCH,'):d.index("/* the sensor's colour tuning")]
    setup=r"""
#include <assert.h>
#include <stdio.h>
#include "camera_isp.c"
typedef struct {uint32_t numer,denom;} mach_timebase_info_data_t;
static int mach_timebase_info(mach_timebase_info_data_t *t){t->numer=t->denom=1;return 0;}
static unsigned position,moves;
static void say(const char *fmt,...){(void)fmt;}
static ssize_t command(int fd,const void *data,size_t n) {
    const struct hakios_camera_command *c=data;
    assert(fd==1 && n==sizeof *c && c->command==HAKIOS_CAMERA_FOCUS && c->a>=180 && c->a<=579);
    position=c->a;moves++;return n;
}
#define write command
"""
    code=setup+clock+lens+(P1/'tests/camera_structure.c').read_text()
    with tempfile.TemporaryDirectory() as tmp:
        exe=Path(tmp)/'structure'
        subprocess.run(['clang','-std=c11','-O2','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
            '-fno-sanitize-recover=all','-I',src,'-x','c','-','-o',exe],input=code,text=True,check=True)
        return subprocess.check_output([exe],text=True)
class Structure(unittest.TestCase):
    def test_production_lens_and_raw(self):
        self.assertIn('repeat-mask checks passed',run_test())
    def test_paired_rows(self):
        sample='hakios: camera: P1dark: seq=12 k=7 mix=1000 n=15040 y=440814/384 c=56000/148 hi=13167/8 max=82/82\n'
        v=shadow.analyse(sample)
        self.assertEqual(v['full_strength']['totals']['hi_out'],8)
        for bad in (sample+sample,sample.replace('/384','/105'),sample.replace('n=15040','n=20'),
                    sample.replace('k=7','k=1'),sample.replace('c=','c=!'),sample.replace('/8 max','/0 max')):
            with self.assertRaises(RuntimeError):shadow.analyse(bad)
if __name__=='__main__':print(run_test())
