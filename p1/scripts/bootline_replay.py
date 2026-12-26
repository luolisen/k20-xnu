"""Reproduce the two-byte truncation and validate the complete replacement on an exact AV pair."""
import argparse,json,os,re
from snapshot import PRIVATE,ROOT,check
from pack_ram import unpack_xnup,sha
from store_recovery import write_json
from store_live import verify_start,summary
from store_candidate import safe,check_dir
import bootline

def run(stamp):
    d=PRIVATE/'runs'/stamp
    check_dir(d)
    blob=unpack_xnup(safe(d/'ios.xnup').read_bytes())
    raw=safe(d/'kernel.log').read_bytes()
    info=json.loads(safe(d/'candidate.json').read_bytes())
    returned=json.loads(safe(d/'returned-store.json').read_bytes())
    base=summary(PRIVATE/'runs'/returned['run'])
    verify_start(base,returned['counter']-1)
    check(base['no_host_payload'] and returned['desktop'] and returned['installed_slot_verified']
        and returned['package']==info['package']==base['package'] and info['trial']==stamp
        and set(blob)=={'cmdline','kernel','ramdisk','p1map','p1lab'}
        and info['kernel_sha256']==sha(blob['kernel']) and info['root_sha256']==sha(blob['ramdisk'])
        and info['loader_sha256']==sha(safe(d/'loader.efi').read_bytes()) and info['handset_av']
        and sha(safe(d/'ios.xnup').read_bytes())==info['payload_sha256']
        and b'P1 store: sparse RAM mailbox' in raw and b'physical writes disabled' in raw
        and b'panic(cpu' not in raw and (d/'interactive-returned').is_file(),'incomplete AV trial evidence')
    return d,blob,raw,info,returned

def compare(failure,success):
    a,x,bad,u,old=run(failure);b,y,good,v,new=run(success)
    check(all(x[k]==y[k] for k in ('kernel','ramdisk','p1map')) and x['p1lab'][:-32]==y['p1lab'][:-32]
          and x['p1lab'][-32:]!=y['p1lab'][-32:] and u['operation']==v['operation']
          and u['loader_sha256']!=v['loader_sha256'],'unrelated trial pair')
    oldcmd=x['cmdline'][:-1].decode('ascii');cmd=y['cmdline'][:-1].decode('ascii')
    check(oldcmd.count(' wifi_wait=10 ')==1 and oldcmd.replace(' wifi_wait=10 ',' ')==cmd
          and oldcmd.endswith('var_hfs=ufs_darwin_data'),'unexpected change in command line')
    cut=bootline.planned(oldcmd)
    check(cut['remaining']==-2 and bootline.observed(oldcmd[:-2],bad)['remaining']==0
          and b'init: requested persistent volume /dev/ufs_darwin_da unavailable' in bad
          and b'init: writable data setup failed' in bad and b'init: /private/var on /dev/ufs_darwin_data' not in bad
          and b'P1 store: reads=0 writes=0 bytes=0 flushes=0 errors=0 checked=0 physical=0' in bad,
          'not the expected rejected mount')
    ok=bootline.observed(cmd,good)
    verified=json.loads((ROOT/f'evidence/p1/store-candidate-{success}.json').read_bytes())
    check(verified['bootline']==ok and verified['mounted'] and verified['springboard'] and
          verified['io']['physical']==verified['io']['errors']==0 and verified['readback']['fsck']
          and b'P1 boot: command line too long' in (b/'loader.efi').read_bytes(),'missing successful return')
    report=dict(kernel_sha256=u['kernel_sha256'],root_sha256=u['root_sha256'],system_sha256=u['system_sha256'],
        original=dict(run=failure,loader=u['loader_sha256'],**cut,missing_bytes=2,mounted=False,writes=0,returned=old),
        retry=dict(run=success,loader=v['loader_sha256'],**ok,mounted=True,returned=new),
        changed='removed redundant wifi_wait=10 and rejected overflow in the loader',physical_data_writes=False)
    write_json(ROOT/'evidence/p1/bootline-151.json',report)
    print('Same kernel and files, overflow reproduced and corrected. Spare bytes:',ok['remaining'])
if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('original');ap.add_argument('retry');a=ap.parse_args()
    compare(a.original,a.retry)
