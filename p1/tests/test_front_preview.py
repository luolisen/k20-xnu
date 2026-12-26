import sys,struct,subprocess,tempfile,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import front_survey as survey,front_return as r,front_travel as ft
import front_preview as preview,ram

class Preview(unittest.TestCase):
    def test_positions(self):
        a,b,c=[(r.PRIVATE/'runs'/name/'kernel.log').read_text(errors='replace')
               for name in (r.R142,r.R143,'20261220T111023Z')]
        tab,_,_=r.geometry()
        rows=[]
        def add(k,us,v):
            rows.append(struct.pack('<3I3h',k,us,survey.locate(tab,v)[2],*v))
        for v in ft.receive(ft.GROUP,a):
            if v[0]<=2:add(0 if v[0]==0 else 2,0,v[2:])
        for v in ft.receive(ft.SAMPLE,a):add(1 if not v[0] else 4,v[2],v[3:6])
        for v in survey.sequence([tuple(map(int,m)) for m in survey.INITIAL.findall(b)]):add(3,0,v)
        for v in ft.receive(ft.GROUP,c):add(3 if v[0]==2 else 6,0,v[2:])
        for v in ft.receive(ft.SAMPLE,c):add(5,v[2],v[3:6])
        def start(log,group):
            values=[survey.locate(tab,v[2:])[2] for v in ft.receive(ft.GROUP,log) if v[0]==group]
            return (sum(values)+len(values)//2)//len(values)
        data=survey.packet()+struct.pack('<3I',start(a,0),start(a,2),start(c,2))+b''.join(sorted(rows,key=lambda r:r[0]))
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/'positions'
            subprocess.run(['clang','-Wall','-Wextra','-Werror','-O2','-fsanitize=address,undefined',
                '-fno-sanitize-recover=all',P1/'tests/front_position.c','-o',exe],check=True)
            subprocess.run([exe],input=data,check=True)
    def test_args(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);small=d/'root-camfront.apfs'
            (d/'front-preview').write_bytes(b's5k3t2\n');(d/'from-store.json').touch()
            cmd=ram.adaptive_args(ram.ios_args(0,7,small,'perf',False,0,5,3,False,False,3,0,False,2))+' cam_warmup=4'
            got=preview.args(cmd,d,small)
            self.assertIn('cam_front_session=1 p1_ui_guard=1',got)
            self.assertLess(len(got),500)
            for k in ('cam_hall=12','p1_join=1','p1_cycle=1','cam_front_shot=1','cam_front_motor=1','p1_bus=1','loader_return_after=20'):
                with self.assertRaises(RuntimeError): preview.args(cmd+' '+k,d,small)
    def test_front_reservation(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/'lifetime'
            subprocess.run(['clang','-std=c11','-O2','-Wall','-Wextra','-Werror','-pthread',
                '-fsanitize=address,undefined','-fno-sanitize-recover=all','-I',P1/'src','-DP1_FRONT_PREVIEW=1',
                P1/'tests/camera_lifetime.c','-o',exe],check=True)
            subprocess.run([exe],timeout=30,check=True)
    def test_shared_pool(self):
        # Compile the very same borrow check with mocked allocation/state flags.
        f=r.S/'kernel/bsd/dev/hakios.raphael-front-preview.h'
        src=f.read_text().split('static bool\nfront_session_borrow_locked(void)',1)[1].split('static int\nraphael_front_select',1)[0]
        decl='''#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
typedef size_t vm_size_t;
#define FRONT_SLOT_BYTES 6324224u
#define RAPHAEL_SLOTS 3
#define RAPHAEL_MAX_FRAME_BYTES (64ull<<20)
static uint64_t front_pool,front_pool_bytes,raphael_session_pool,raphael_session_bytes;
static bool raphael_session_enabled,rear_stop_requested,raphael_session_active,
 raphael_session_reading,raphael_session_copying,raphael_session_streaming,raphael_session_wanted,
 front_active,front_reading,front_copying,front_wanted,raphael_preview_fault;
static struct {bool retain;} raphael_session_hw,front_hw;
static bool front_session_borrow_locked(void)
'''
        code='#include <stddef.h>\n'+decl+src+'''
int main(void) {
 bool *flag[]={&raphael_session_enabled,&rear_stop_requested,&raphael_session_active,
  &raphael_session_reading,&raphael_session_copying,&raphael_session_streaming,&raphael_session_wanted,
  &raphael_session_hw.retain,&front_active,&front_reading,&front_copying,&front_wanted,
  &front_hw.retain,&raphael_preview_fault};
 raphael_session_enabled=rear_stop_requested=true;
 raphael_session_bytes=45121536;
 assert(!front_session_borrow_locked());
 raphael_session_pool=1;
 for(unsigned n=0;n<16384;n++){
    for(unsigned i=0;i<14;i++)*flag[i]=(n>>i)&1;
    front_pool=front_pool_bytes=0;
    assert(front_session_borrow_locked()==(n==3));
    assert(front_pool==(n==3) && front_pool_bytes==(n==3?3*FRONT_SLOT_BYTES:0));
 }
 for(unsigned i=0;i<14;i++)*flag[i]=i<2;
 raphael_session_bytes=3*FRONT_SLOT_BYTES-1;
 assert(!front_session_borrow_locked());
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/'pool'
            subprocess.run(['clang','-std=c11','-Wall','-Wextra','-Werror','-O2','-fsanitize=address,undefined',
                '-fno-sanitize-recover=all','-x','c','-','-o',exe],input=code,text=True,check=True)
            subprocess.run([exe],check=True)
