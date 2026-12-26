import subprocess,tempfile,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]

class Lifetime(unittest.TestCase):
    def test_transitions(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/'stream'
            subprocess.run(['clang','-std=c11','-O2','-Wall','-Wextra','-Werror','-pthread',
                '-fsanitize=address,undefined','-fno-sanitize-recover=all','-I',P1/'src',
                P1/'tests/camera_lifetime.c','-o',exe],check=True)
            output=subprocess.check_output([exe],text=True,timeout=30)
            self.assertRegex(output,r'transitions=960 created=(\d+) reaped=\1 .*peak=1 errors=2 early=1 refused=2')

class WorkerLog(unittest.TestCase):
    def test_cdev_drain(self):
        import sys
        sys.path.insert(0,str(P1/'scripts'))
        import camera_lifetime as life
        t=('stream: frames begin (format 0)\nRaphael stream start accepted: id=1 graph=0\n'
           'Raphael complete-frame prefetch: enabled=1 bytes=15024120 error=0\n'
           'raphael-camera: session=1 start=1, persistent\nstream: stop (0 frames, 0 pictures given)\n'
           'Raphael prefetch drained: reads=1 taken=0 cancelled=1\n'
           'raphael-camera: session=1 end ok=1 stopped=1 cleanup=1 completed=4 delivered=1 elapsed=683 ms\n'
           'the frames stopped (0)\nRaphael stream stop complete: 518.58 ms, worker-joined=1 id=1\n')
        r=life.events(t)['prefetch'][0]
        self.assertEqual((r['reads'],r['taken'],r['unconsumed'],r['token_seen']),(1,0,1,True))
        for a,b in [('taken=0','taken=2'),('reads=1','reads=2'),('cancelled=1','cancelled=2'),
                    ('stopped (0)','stopped (1)'),('enabled=1','enabled=0'),('completed=4','completed=0'),
                    ('0 pictures','1 pictures'),('delivered=1','delivered=0')]:
            with self.subTest(a=a),self.assertRaises(RuntimeError):life.events(t.replace(a,b))
        with self.assertRaises(RuntimeError):
            life.events(t.replace('reads=1','reads=2').replace('delivered=1','delivered=2'))

    def test_matched_pairs(self):
        import sys
        sys.path.insert(0,str(P1/'scripts'))
        import camera_lifetime as life
        sample=('stream: frames begin (format 0)\nRaphael stream start accepted: id=1 graph=0\n'
            'raphael-camera: session=2 start=1, persistent\nstream: stop (72 frames, 72 pictures given)\n'
            'raphael-camera: session=2 end ok=1 stopped=1 cleanup=1 completed=75\n'
            'Raphael stream stop complete: 138.05 ms, worker-joined=1 id=1\n'
            'Raphael stream stop idle: worker-started=0 id=1\n')
        result=life.events(sample)
        self.assertEqual(result['idle_stops'],[1])
        self.assertEqual(result['workers'],[dict(worker=1,session=2,closed=True,graph=False,join_ms=138.05)])
        for a,b in [('id=1 graph','id=2 graph'),('joined=1 id=1','joined=1 id=2'),('end ok=1','end ok=0'),
                    ('started=0 id=1','started=0 id=2'),('session=2 end','session=3 end'),('stop complete:','unknown:')]:
            with self.subTest(a=a),self.assertRaises(RuntimeError):life.events(sample.replace(a,b))
        for text in (sample+sample,sample+'Raphael stream join failed: error=1',
                     sample.replace('stream: stop (','Raphael stream stop idle: worker-started=0 id=1\nstream: stop (')):
            with self.assertRaises(RuntimeError):life.events(text)
