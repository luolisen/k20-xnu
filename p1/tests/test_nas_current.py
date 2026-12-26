from pathlib import Path
import sys,tempfile,subprocess,unittest
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
from pack_ram import S
import modem_refs
class NasStatus(unittest.TestCase):
    def test_libqmi(self):
        expected={'data/qmi-service-'+name+'.json' for name in ('nas','dms','loc')}
        expected.update('src/libqmi-glib/qmi-enums-'+name+'.h' for name in ('nas','dms','loc'))
        expected.add('src/libqmi-glib/qmi-flags64-loc.h')
        self.assertEqual(set(modem_refs.verify()['blobs']),expected)
        for path in sorted(expected):
            self.assertTrue(modem_refs.source(path))
    def test_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);(d/'sys').mkdir()
            for name in ('hakios.nas.h','hakios.qrtr.h'):(d/'sys'/name).symlink_to(S/'kernel/bsd/sys'/name)
            exe=d/'nas';tests=S/'tools/qmi-test'
            subprocess.run(['clang','-std=c11','-Wall','-Wextra','-Werror','-O1',
                '-fsanitize=address,undefined','-fno-sanitize-recover=all','-I',d,'-I',tests/'shim','-I',tests,
                P1/'tests/nas-current.c',S/'kernel/bsd/dev/hakios.nas.c','-o',exe],check=True)
            self.assertIn('PASS NAS',subprocess.check_output([exe],text=True))
    def test_registration(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/'registration'
            subprocess.run(['clang','-std=c11','-Wall','-Wextra','-Werror','-O1',
                '-fsanitize=address,undefined','-fno-sanitize-recover=all','-I',P1/'src',
                P1/'tests/registration.c','-o',exe],check=True)
            subprocess.run([exe],check=True)
