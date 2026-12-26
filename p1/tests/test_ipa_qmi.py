"""Compile the actual cold QMI owner and exercise safety and reply gates."""
import os,sys,subprocess,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import ipa_qmi
from pack_ram import S
class Qmi(unittest.TestCase):
    def test_source(self):
        self.assertEqual(ipa_qmi.references()['definitions']['QMI_SEND_REQ_TIMEOUT_MS'],60000)
    def test_profile(self):
        args='ufs=2 ufs_write=0 p1_rmtfs=1 modem=0 ipa_preboot=6 adsp=0 wifi=1 chg=0'
        ipa_qmi.profile(args)
        ipa_qmi.profile(args+' p1_wan=1',True)
        with self.assertRaises(RuntimeError):ipa_qmi.profile(args,True)
        for t in args.split():
            with self.assertRaises(RuntimeError):ipa_qmi.profile(args.replace(t,''))
        for bad in ('ufs_native=1','p1_gsi=3','p1_md=0','var_hfs=ufs_darwin_data','ufs_write=1',
                    'modem=1','p1_bus=3','loader_return_after=60','cam_front_probe=3','p1_wan=1',
                    'modem_ipa_data_off=1','p1_rmtfs=0','ipa_preboot=6'):
            with self.assertRaises(RuntimeError):ipa_qmi.profile(args+' '+bad)
        self.assertFalse(ipa_qmi.evidence('p1qmi: handshake complete=1 wan_allowed=0')['complete'])
    def test_actual_owner(self):
        with tempfile.TemporaryDirectory() as d:
            exe=Path(d)/'owner'
            subprocess.run(['clang','-std=c11','-O1','-Wall','-Wextra','-Werror','-Wno-unused-function',
                '-fsanitize=address,undefined','-fno-sanitize-recover=all','-I',S/'kernel/bsd/dev',
                S/'components/cellular/test-ipa-qmi.c','-o',exe],check=True)
            out=subprocess.check_output([exe],text=True)
            self.assertIn('PASS IPA control',out)
            self.assertIn('p1qmi: cold init bytes=154 ssr=0',out)
            self.assertFalse(ipa_qmi.evidence(out)['complete'])
