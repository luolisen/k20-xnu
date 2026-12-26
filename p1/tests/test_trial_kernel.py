"""Run the actual payload builder with the logged phone arguments, without USB."""
import json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from snapshot import PRIVATE
from pack_ram import P,S,unpack_xnup
from ios_images import digest,make_payload
import store_dev,store_package,trial_kernel as tk,ram

class TrialKernel(unittest.TestCase):
    package='20261220T025420Z'
    def test_pinned_payload(self):
        src=PRIVATE/'runs/20261220T032440Z'
        trial=P/'out/validated/ios-99'
        args=(trial/'trial-args').read_text().splitlines()
        self.assertEqual((src/'kernel-from-store').read_text().strip(),self.package)
        self.assertEqual(json.loads((src/'from-store.json').read_bytes())['package'],self.package)
        # The active package can change. Replay against the measured record.
        with patch.object(store_dev,'last',return_value={'package':self.package}):
            kernel=tk.snapshot(args[0],args[1:])
        self.assertEqual(digest(kernel),'4e1aa27f1b8932ea6ab5fb820fd779b8399e851d79beef9ce2989aad57d7cdc8')
        self.assertEqual(digest(kernel),digest(trial/'kernel.macho'))
        original=src/'ios.xnup'
        argv=unpack_xnup(original.read_bytes())['cmdline'].rstrip(b'\0').decode()
        store_dev.check_profile(src,argv)
        with tempfile.TemporaryDirectory() as tmp:
            built=make_payload(Path(tmp)/'ram.xnup',trial/'root-camcycle.apfs',argv,cache=src/'local.map',kernel=kernel)
            self.assertEqual(digest(built),digest(original))
            self.assertEqual(digest(built),'484600bdde3c4a0c20410fb51c65f0c6cc3c0ecd7dd3abcfc73b21ecfaf4750d')
    def test_wrong_selection(self):
        self.assertEqual(tk.snapshot('device',['--installed',self.package]),S/'build/artifacts/kernel.macho')
        pin='--installed-kernel'
        for variant,args in [('device',[pin,'--installed',self.package]),('store',[pin,'--installed',self.package]),
                             ('camgesture',[pin,pin,'--installed',self.package]),('camcycle',[pin]),
                             ('perf',[pin,'--installed']),('camcycle',[pin,'--installed','x','--installed','x'])]:
            with self.subTest(args=args),self.assertRaises(RuntimeError):tk.snapshot(variant,args)
        with patch.object(store_dev,'last',return_value={'package':'other'}):
            with self.assertRaises(RuntimeError):tk.selected('camcycle',self.package)
        with patch.object(store_dev,'last',return_value={'package':self.package}),patch.object(tk,'digest',return_value='0'*64):
            with self.assertRaises(RuntimeError):tk.selected('perf',self.package)
    def test_crossed_package(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(store_dev,'check_profile'),patch.object(ram,'run_payload') as send:
            d=Path(tmp)
            (d/'local.map').touch()
            (d/'kernel-from-store').write_text(self.package+'\n')
            (d/'from-store.json').write_text(json.dumps(dict(package='other')))
            with self.assertRaisesRegex(RuntimeError,'wrong installed kernel source'):
                ram.ios('xnuloader',d,0,7,(d/'system-radio.apfs',d/'root-camcycle.apfs'),'perf',bt=9,camera=5,compat=True,af=3,fast_bt=True,ipa=2)
            send.assert_not_called()
