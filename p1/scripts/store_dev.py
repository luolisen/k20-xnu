"""Temporary development kernels after Android removal. Always boot a RAM
loader and an immutable, verified System slot. Never mount installed /var.
The device returns to its installed boot image after the operator ends a run.
"""
import re,time
from snapshot import PRIVATE,check
from store_layout import STORE
import store_manage as mg,store_live as live,store_package as pkg,restart_route,ram
from store_recovery import write_json
from ios_images import digest

def last(package):
    state=mg.load(STORE/'last-completed.json')
    check(state['complete'] and state['source']==(ram.PRE/'.target').read_text() and
          state['action'] in ('install','update','select','refresh') and state['package']==package and
          state['verified_gpt_luns']==6 and state['boot_sha256_verified'] and state['hfsx_headers_valid'],
          'expected last completed installation')
    mg.session_state(package,state['rollback'])
    return state

def prepare(a,dest,system):
    check(a.action=='ios' and a.local and not a.seconds and not a.from_fastboot and
          a.lab is None and not a.use_var and not a.lab_bus and not a.shadow and not a.capture_journal and
          not a.replay_journal and a.variant not in ('store','data','field') and a.mode=='DEBUG' and
          a.cpus==7,'only temporary, RAM data diagnostics are supported')
    state=last(a.installed)
    folder,rec=pkg.verify(a.installed)
    check(digest(system)==rec['record']['system_sha256'],'installed system differs from debug tree')
    check(dest.parent==PRIVATE/'runs' and dest.resolve()==dest and not (dest/'local.map').exists(),'new run required')
    (dest/'local.map').write_bytes((folder/'slot.map').read_bytes())
    write_json(dest/'from-store.json',dict(package=a.installed,operation=state['operation'],slot=rec['record']['slot'],
               crc=rec['record']['crc32'],system_bytes=rec['record']['system_length'],data='ram'))
    ram.trusted_boot(a.mode)
    return folder

def enter(package):
    # Retrieve the final kernel log without replacing it with an idle OEM log.
    serial=live.idle(package)
    check(restart_route.request(serial)==ram.stock_for_boot(True),'unexpected bootloader')
    ram.log('factory bootloader reached from a clean installed stop')

def check_profile(dest,cmd):
    info=mg.load(dest/'from-store.json')
    base,meta=pkg.verify(info['package'],False)
    check((dest/'local.map').read_bytes()==(base/'slot.map').read_bytes() and
          info['crc']==meta['record']['crc32'] and info['system_bytes']==meta['record']['system_length'] and
          not (dest/'lab.map').exists() and info['data']=='ram','wrong installed diagnostic source')
    fields=cmd.split()
    names=[t.split('=',1)[0] for t in fields]
    check(len(set(names))==len(names),'duplicate diagnostic argument')
    check(fields.count('ufs_write=0')==1 and not any(t.startswith(('ufs_native','p1_bus=','var_hfs=',
          'p1_md=','p1_gen=','loader_return_after=','p1_cut=')) or
          t.startswith('ufs_write=') and t!='ufs_write=0' for t in fields),'diagnostic attempted storage access')
    if 'ufs=2' in fields:
        check('p1_rmtfs=1' in fields,'radio-only UFS required')
    else:check('ufs=0' in fields,'unknown UFS mode')

def hung_ram_only(dest,result,raw):
    """Check the loader's captured final log, not an arbitrary live log."""
    check(dest.resolve()==dest and dest.parent==PRIVATE/'runs' and
          re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',dest.name),'invalid RAM run')
    check(re.fullmatch(r'hung [1-9][0-9]* 0',result) and
          mg.load(dest/'results.json')['result']==result and
          (dest/'request-stop').is_file() and not any((dest/n).exists() for n in
          ('interactive','installed-package','interactive-returned','returned-store.json',
           'lab.map','lab.json','use-var','lab-bus','candidate.json')),'not a stopped RAM diagnostic')
    check(raw==(dest/'kernel.log').read_bytes() and b'THE KERNEL HUNG on core ' in raw and
          b'== END OF LOG ==' in raw and b'P1 store: dedicated HFSX mailbox' not in raw and
          b'P1 auto: embedded kernel' not in raw,'wrong or incomplete hung log')
    payload=ram.unpack_xnup((dest/'ios.xnup').read_bytes())
    cmd=payload['cmdline'].rstrip(b'\0')
    check(set(payload)=={'cmdline','p1map','kernel','ramdisk'} and
          payload['p1map']==(dest/'local.map').read_bytes() and cmd and cmd in raw and
          b'P1 RAM: XNUP, no recovery, no block writes' in (dest/'loader.log').read_bytes() and
          b'RMTFS four private UFS snapshots in RAM' in raw,'unexpected RAM diagnostic')
    check_profile(dest,cmd.decode('ascii'))

def return_installed(dest,*,hung=False):
    info=mg.load(dest/'from-store.json')
    check(last(info['package'])['operation']==info['operation'],'installed package changed')
    check(ram.devices()==['xnuloader'] and ram.var('xnuloader','product')=='xnuloader','temporary loader missing')
    result=ram.var('xnuloader','result')
    if hung:
        check(result.startswith('hung '),'loader must independently report hung')
        raw=ram.fetch('xnuloader',dest/'hung-readback.log')
        hung_ram_only(dest,result,raw)
        check(ram.var('xnuloader','result')==result,'loader state changed')
        write_json(dest/'cold-after-hang.json',dict(result=result,log_sha256=ram.sha(raw),
                   method='verified RAM diagnostic, firmware cold reset',orderly=False))
    else:
        check(result.startswith(('returned','not-started','idle')),'temporary kernel not idle')
    check(b'P1 RAM: XNUP' in (dest/'loader.log').read_bytes(),'not temporary loader')
    check('OKAY' in ram.fb('xnuloader','reboot',timeout=15),'normal reboot declined')
    watch_return(dest,info)

def watch_return(dest,info):
    """Collect installed iOS evidence only after firmware accepted the reboot."""
    time.sleep(4)
    marker=live.newrun(info['package']);(marker/'method').write_text('return-from-diagnostic\n')
    ser,result=live.match(info['package'],155)
    check(result.startswith('running'),'installed slot did not restart')
    (marker/'token-ok').touch()
    ram.fetch(ser,marker/'loader.log',True)
    motion=mg.load(pkg.location(info['package'])/'package.json').get('motion') is True
    (marker/'interactive-start').write_text(str(time.time())+'\n')
    start=time.monotonic()
    while time.monotonic()-start<160:
        elapsed=round(time.monotonic()-start)
        check(ram.var(ser,'result',30).startswith('running'),'installed system stopped after RAM test')
        ram.fetch(ser,marker/f'live-{elapsed:04d}.log',True)
        r=live.summary(marker)
        if r['springboard'] and r['graphics'] and r['data'] and r['touch']:
            live.verify_start(r)
            live.record(marker)
            write_json(dest/'returned-store.json',dict(package=info['package'],run=marker.name,
                counter=r['data'][1],installed_slot_verified=True,desktop=True))
            ram.log('installed iOS returned with verified desktop',marker.name)
            return
        check(not r['panic'] and not r['data_error'],'boot failure after RAM trial')
        # G7 can replace the entire console in less than six seconds.
        time.sleep(1 if motion and elapsed<125 else 6)
    live.record(marker)
    raise RuntimeError('desktop confirmation pending; iOS was left running')

def recover_hung(run):
    """Explicit recovery of a stopped RAM diagnostic. Never target a mounted slot."""
    import fcntl
    check(re.fullmatch(r'\d{8}T\d{6}Z',run),'invalid diagnostic timestamp')
    dest=PRIVATE/'runs'/run
    check(dest.resolve()==dest and (dest/'from-store.json').is_file() and
          (dest/'request-stop').is_file() and not (dest/'cold-after-hang.json').exists() and
          not (dest/'installed-package').exists(),'not an unrecovered diagnostic run')
    with (PRIVATE/'ram.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        hung_ram_only(dest,mg.load(dest/'results.json')['result'],(dest/'kernel.log').read_bytes())
        return_installed(dest,hung=True)

if __name__=='__main__':
    import argparse,os
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=['recover-hung'])
    ap.add_argument('--run',required=True)
    recover_hung(ap.parse_args().run)
