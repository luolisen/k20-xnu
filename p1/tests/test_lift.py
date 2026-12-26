"""Run production integer geometry against the actual private rest samples. No USB."""
import re,struct,subprocess,sys,tempfile,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import lift_inputs as lift
class Lift(unittest.TestCase):
    def test_position(self):
        with tempfile.TemporaryDirectory() as work:
            binary=Path(work)/'lift'
            subprocess.run(['clang','-O1','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                '-fno-sanitize-recover=all',P1/'tests/lift.c','-o',binary],check=True)
            raw=(lift.PRIVATE/'runs'/lift.REST/'kernel.log').read_bytes()
            samples=re.findall(rb'p1hall-private: index=\d+ ms=\d+ xyz=(-?\d+),(-?\d+),(-?\d+)',raw)
            self.assertEqual(len(samples),8)
            subprocess.run([binary],input=lift.packet()+b''.join(struct.pack('<3h',*map(int,row)) for row in samples),check=True)
    def test_motor_inputs(self):
        data=lift.provenance()
        self.assertEqual(len(data['static_exports']),4)
        self.assertEqual(len(data['verified_motor_gpio_addresses']),5)
    def test_gates(self):
        with tempfile.TemporaryDirectory() as work:
            binary=Path(work)/'gates'
            (binary.parent/'kern').mkdir()
            (binary.parent/'kern/timer_call.h').touch()
            subprocess.run(['clang','-O1','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                '-fno-sanitize-recover=all','-I',work,P1/'tests/lift-gates.c','-o',binary],check=True)
            subprocess.run([binary],check=True)
    def test_stroke(self):
        with tempfile.TemporaryDirectory() as work:
            binary=Path(work)/'stroke'
            subprocess.run(['clang','-O1','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                '-fno-sanitize-recover=all',P1/'tests/stroke.c','-o',binary],check=True)
            subprocess.run([binary],check=True)
    def test_pilot(self):
        with tempfile.TemporaryDirectory() as work:
            binary=Path(work)/'pilot'
            (binary.parent/'kern').mkdir()
            (binary.parent/'kern/timer_call.h').touch()
            subprocess.run(['clang','-O1','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                '-fno-sanitize-recover=all','-I',work,P1/'tests/pilot.c','-o',binary],check=True)
            subprocess.run([binary],check=True)
    def test_pilot_evidence(self):
        log=('p1pilot: leg=0 armed=1 command=1 n=4 ms=40 off=1 q=517,527,537,547\n'
             'p1pilot: leg=1 armed=1 command=1 n=4 ms=40 off=1 q=537,527,517,507\n'
             'p1pilot: timers=1 ready=1 base=507 peak=547 away=547 back=507 phase=5 trip=0 off=1 down=1 clean=1 restored=1 ok=1 motor=1\n')
        self.assertTrue(lift.pilot_result(log*2)['passed'])
        for k,v in [('leg=1','leg=0'),('n=4','n=0'),('trip=0','trip=6'),('back=507','back=540'),
                    ('off=1','off=0'),('restored=1','restored=0'),('command=1','command=0'),('ms=40','ms=49')]:
            self.assertFalse(lift.pilot_result(log.replace(k,v))['passed'])
        self.assertFalse(lift.pilot_result(log+log.replace('ms=40','ms=49'))['complete'])
        self.assertIsNone(lift.pilot_result('')['motor_command'])
    def test_wave(self):
        self.assertTrue(lift.check_wave_inputs())
        with tempfile.TemporaryDirectory() as work:
            binary=Path(work)/'wave'
            subprocess.run(['clang','-O1','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                '-fno-sanitize-recover=all',P1/'tests/wave.c','-o',binary],check=True)
            subprocess.run([binary],check=True)
    def test_field_replay(self):
        sample=list(struct.iter_unpack('<3h',lift.packet()[8:-4]))[-1]
        rows=['p1field-private: i=%s ms=%s xyz=%d,%d,%d q=507 valid=1 home=1'%(i,10*i+8,*sample) for i in range(128)]
        rows+=['p1field: samples=128 valid=128 home=128 span=0 elapsed=1278 down=1 restored=1 idle=1 motor=0']
        log='\n'.join(rows)+'\n'
        self.assertTrue(lift.field_result(log*2)['complete'])
        for bad in [log.replace('q=507','q=508',1),log.replace('i=72 ','i=71 '),log.replace('motor=0','motor=1'),log.replace('home=128','home=127')]:
            self.assertFalse(lift.field_result(bad)['complete'])
