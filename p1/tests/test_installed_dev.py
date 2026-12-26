"""No USB, no flash. Negatives for the post-install RAM diagnostic and recovery."""
import sys,unittest,tempfile,types
from unittest.mock import patch
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import store_dev as dev,store_replay as replay,store_recovery as media,store_probe as probe,ram
class InstalledDev(unittest.TestCase):
    def test_cold_recovery_only_for_matching_hung_ram_log(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t).resolve()
            d=root/'runs/20261219T235455Z';d.mkdir(parents=True)
            media.write_json(d/'from-store.json',dict(package='p',crc=5,system_bytes=4096,data='ram'))
            media.write_json(d/'results.json',dict(result='hung 128 0'))
            (d/'request-stop').touch()
            (d/'slot.map').write_bytes(b'map')
            (d/'local.map').write_bytes(b'map')
            (d/'loader.log').write_bytes(b'P1 RAM: XNUP, no recovery, no block writes')
            cmd=b'ufs=2 ufs_write=0 p1_rmtfs=1'
            payload=dict(cmdline=cmd+b'\0',kernel=b'k',ramdisk=b'r',p1map=b'map')
            raw=b'THE KERNEL HUNG on core 700\n'+cmd+b'\nRMTFS four private UFS snapshots in RAM\n== END OF LOG =='
            (d/'kernel.log').write_bytes(raw);(d/'ios.xnup').touch()
            meta=dict(record=dict(crc32=5,system_length=4096))
            with patch.object(dev,'PRIVATE',root),patch.object(dev.pkg,'verify',return_value=(d,meta)), \
                 patch.object(ram,'unpack_xnup',return_value=payload):
                dev.hung_ram_only(d,'hung 128 0',raw)
                for state in ['running 7 0','returned 128 0','hung 129 0','hung 128 1']:
                    with self.assertRaises(RuntimeError):dev.hung_ram_only(d,state,raw)
                for name in ('lab.map','installed-package','use-var','interactive','returned-store.json'):
                    (d/name).touch()
                    with self.assertRaises(RuntimeError):dev.hung_ram_only(d,'hung 128 0',raw)
                    (d/name).unlink()
                with self.assertRaises(RuntimeError):dev.hung_ram_only(d,'hung 128 0',raw+b'!')
                for b in (b'P1 store: dedicated HFSX mailbox',b'P1 auto: embedded kernel'):
                    (d/'kernel.log').write_bytes(raw+b)
                    with self.assertRaises(RuntimeError):dev.hung_ram_only(d,'hung 128 0',raw+b)
                payload['cmdline']=cmd+b' p1_bus=3'
                raw=raw.replace(cmd,payload['cmdline']);(d/'kernel.log').write_bytes(raw)
                with self.assertRaises(RuntimeError):dev.hung_ram_only(d,'hung 128 0',raw)
    def test_projection(self):
        b=4096
        seeds=[(5*b,b),(11*b,b)]
        prior=[(0,7*b),(8*b,b),(9*b,b),(11*b,8*b)]
        self.assertEqual(replay.projected_ranges(5*b,7*b,prior,seeds),[(5*b,2*b),(8*b,2*b),(11*b,b)])
        self.assertEqual(replay.projected_ranges(0,b,[(0,b)],[(0,b)]),[(0,b)])
        for ranges in [[],[(0,4096)],[(0,8193)],[(1,8192)],[(0,0)],[(0,-4096)],[(4096,4096)]]:
            with self.assertRaises(RuntimeError):replay.projected_ranges(0,8192,ranges)
    def test_no_mounted_data_or_timer(self):
        with tempfile.TemporaryDirectory() as t:
            d=Path(t).resolve()
            media.write_json(d/'from-store.json',dict(package='p',crc=5,system_bytes=4096,data='ram'))
            (d/'slot.map').write_bytes(b'map')
            (d/'local.map').write_bytes(b'map')
            meta=dict(record=dict(crc32=5,system_length=4096))
            with patch.object(dev.pkg,'verify',return_value=(d,meta)):
                for good in ['ufs=0 ufs_write=0','ufs=2 ufs_write=0 p1_rmtfs=1']:
                    dev.check_profile(d,good)
                    for field in ('ufs_write=1','ufs_write=0','ufs_native=1','var_hfs=md2','p1_bus=3','p1_md=0','loader_return_after=12'):
                        with self.assertRaises(RuntimeError):dev.check_profile(d,good+' '+field)
                for bad in ('ufs=2 ufs_write=0','ufs=1 ufs_write=0','ufs=0','ufs=0 ufs_write=1'):
                    with self.assertRaises(RuntimeError):dev.check_profile(d,bad)
                (d/'local.map').write_bytes(b'other')
                with self.assertRaises(RuntimeError):dev.check_profile(d,'ufs=0 ufs_write=0')
    def test_installed_detach_has_no_device_command(self):
        with tempfile.TemporaryDirectory() as t,patch.object(ram.time,'sleep'),patch.object(ram,'devices',return_value=['xnuloader']), \
            patch.object(ram,'var',return_value='running'),patch.object(ram,'fb') as send:
            d=Path(t).resolve()
            (d/'installed-package').touch()
            (d/'request-detach').touch()
            result,raw=ram.monitor_payload('xnuloader',d,0,6)
            send.assert_not_called()
            self.assertEqual((result,raw),('running',b''))
            self.assertFalse((d/'request-detach').exists())
    def test_nonboot_refused_for_upload(self):
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(RuntimeError):
                probe.tmpfs_loopback(types.SimpleNamespace(name='seed'),Path(t))
if __name__=='__main__':unittest.main()
