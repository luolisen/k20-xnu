"""Exercise the new code and reject ambiguous on-device test results."""
from pathlib import Path
import json,shutil,subprocess,sys,tempfile,unittest
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
from pack_ram import S
from snapshot import ROOT,PRIVATE
import camera_watch,gl_device

class Drivers(unittest.TestCase):
    def test_sanitized(self):
        with tempfile.TemporaryDirectory() as td:
            for stem,expected in [('input-owner','ordinary path passed'),
                                  ('link-packet','42 cases plus 360 shortened/unaligned buffers')]:
                with self.subTest(stem=stem):
                    exe=Path(td)/stem
                    subprocess.run(['clang','-std=c11','-O1','-Wall','-Wextra','-Werror',
                        '-fsanitize=address,undefined','-fno-sanitize-recover=all',
                        '-I',P1/'src','-iquote',S/'kernel/bsd/sys',P1/'tests'/(stem+'.c'),'-o',exe],check=True)
                    self.assertIn(expected,subprocess.check_output([exe],timeout=30,text=True))

    def test_watch_refuses_actions(self):
        src=camera_watch.U/'root-camwatch'
        if not src.is_dir():self.skipTest('requires an assembled watch image')
        with tempfile.TemporaryDirectory() as td:
            tree=Path(td).resolve()
            for f in ('etc/rc.jobs','etc/rc','etc/inject.conf','fw/raphael-camera-rear-only',
                    'lib/libhakios.media.dylib','lib/libp1.camera-health.dylib','lib/libhakios.sb.dylib'):
                (tree/f).parent.mkdir(exist_ok=True)
                shutil.copyfile(src/f,tree/f)
            (tree/'bin').mkdir()
            camera_watch.verify(tree)
            for name in camera_watch.FORBIDDEN:
                p=tree/'bin'/name
                p.symlink_to('missing')
                with self.assertRaises(RuntimeError):camera_watch.verify(tree)
                p.unlink()
            for name in ('etc/rc','etc/rc.jobs'):
                f=tree/name
                old=f.read_bytes()
                f.write_bytes(b'/redwood/bin/rwtouch wait 1\n'+old)
                with self.assertRaises(RuntimeError):camera_watch.verify(tree)
                f.write_bytes(old)

class GLReport(unittest.TestCase):
    def test_reject_damaged_runs(self):
        # Restrict this check to the exact positive fixture captured on FD640.
        d=json.loads((ROOT/'evidence/p1/gl-device-115.json').read_bytes())
        f=PRIVATE/'runs'/d['run']/d['early_capture']
        if not f.is_file():self.skipTest('requires the original trial snapshot')
        s=f.read_bytes().decode('utf8','replace').replace('\r','')
        self.assertEqual(gl_device.audit(s)['candidate_totals'],d['candidate_totals'])
        rows=[ln+'\n' for ln in s.splitlines() if ln.startswith('P1tile: build=')]
        self.assertEqual(len(rows),6)
        for old,new in [(rows[3],''),(rows[2],rows[2]*2),(rows[4],rows[4].replace('pass=1','pass=2')),
                        (rows[-1],rows[-1].replace('FD640','software')),
                        ('rejected=58/59/59','rejected=59/59/58'),('mismatch=0/0/0','mismatch=0/1/0'),
                        ('created=1296','created=1297'),('deleted=1296','deleted=1295'),
                        ('P1gl: frame=3','P1gl: frame=2'),('P1tile: end build=candidate',''),
                        (rows[3],'P1tile: mismatch build=candidate\n'+rows[3]),
                        (rows[4],rows[4]+'P1tile: abort\n'),
                        ('$ exec /sbin/launchd.ios','')]:
            with self.subTest(change=old[:35]):
                self.assertIn(old,s)
                with self.assertRaises(RuntimeError):gl_device.audit(s.replace(old,new,1))
