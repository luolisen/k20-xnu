"""Return from a verified RAM-only LOC shutdown stall with a live kernel.
Never use this path for a mounted /var, an unknown loader, or an active run.
Firmware reset is recorded as a failed orderly return, even after G7 boots.
"""
import argparse,fcntl,json,os,re,time
import ram,store_dev,gnss_inputs
from snapshot import PRIVATE,ROOT,check
from store_recovery import write_json
from ios_images import digest
from pack_ram import P,unpack_xnup

def capture(raw,cmd,origin):
    prefix=b'P1 UFS: system verified bytes=%d extents=1 crc=%x '%(origin['system_bytes'],origin['crc'])
    check(cmd in raw and prefix in raw and b'RMTFS four private UFS snapshots in RAM, no file export or writeback' in raw
          and not any(s in raw for s in (b'P1 store: dedicated HFSX',b'P1 auto: embedded kernel',
                b'ufs_darwin_data mounted',b'panic(cpu',b'CPU halted',b'== END OF LOG ==')),
          'unexpected system, write path or terminal state')
    markers=(b'the host asked for the end of the run',b'P1recv: published=',b'P1loc: done=1 registered=1 started=1 stopped=1 cleared=1',
        b'streams=10 answered=10 drained=1',b'P1sensor: done=10 clean=1',b'P1pair: joined=1 active=0 link=0 held=0',
        b'adsp: the audio DSP is off:',b'System shutdown initiated by kernel',b'LAUNCH_SHUTDOWN_TEARDOWN -> WAITING_ON_QUIESCE')
    indices=[raw.find(s) for s in markers]
    check(all(raw.count(s)==1 for s in markers) and indices==sorted(indices),'incomplete or unordered service shutdown')
    tail=raw[indices[-1]+len(markers[-1]):]
    counts=re.findall(rb'(?m)^battery: SOC=[^\n]+ \((\d+) reads,',tail)
    check(counts and b'shutdown ' not in tail and b'P1loc:' not in tail and b'P1sensor:' not in tail,
          'no background progress or shutdown advanced')
    return dict(stopped_sha256=ram.sha(raw[indices[0]:indices[-1]]),reads=int(counts[-1]),log_sha256=ram.sha(raw))

def validate(n,run):
    check(re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',run) and 215<=n<=999,'invalid trial')
    d=PRIVATE/'runs'/run;v=P/f'out/validated/ios-{n}'
    check(d.resolve()==d and (d/'request-stop').is_file() and time.time()-(d/'request-stop').stat().st_mtime>110 and
          (d/'gnss').read_bytes()==b'loc-v02-passive\n' and all(not os.path.lexists(d/k) for k in
          ('use-var','lab.map','installed-package','kernel.log','candidate.json','returned-store.json','cold-after-stall.json')),
          'not a stalled passive RAM run')
    info=json.loads((d/'from-store.json').read_bytes())
    check(info['operation']==store_dev.last(info['package'])['operation'] and info['data']=='ram' and
          b'P1 RAM: XNUP, no recovery, no block writes' in (d/'loader.log').read_bytes() and
          ('run '+run+' ios DEBUG') in (P/f'logs/phone-ios-{n}.log').read_text(),'unknown package or debug run')
    payload=unpack_xnup((d/'ios.xnup').read_bytes())
    cmd=payload['cmdline'].rstrip(b'\0')
    check(set(payload)=={'kernel','ramdisk','p1map','cmdline'} and payload['p1map']==(d/'local.map').read_bytes()
          and payload['kernel']==(v/'kernel.macho').read_bytes() and payload['ramdisk']==(v/'root-device.apfs').read_bytes()
          and b'p1_quit=1' in cmd.split() and b'P1quit: orderly=1 phase=0' in payload['kernel'],'unconfirmed RAM image')
    store_dev.check_profile(d,cmd.decode('ascii'));gnss_inputs.profile(cmd.decode('ascii').split())
    paths=sorted(d.glob('post-stop-*.log'))
    check(len(paths)>=2 and paths[-1].stat().st_mtime-paths[0].stat().st_mtime>40 and
          all(f.resolve()==f and f.stat().st_mtime>(d/'request-stop').stat().st_mtime for f in paths),'short or missing shutdown interval')
    data=[capture(f.read_bytes(),cmd,info) for f in paths]
    check(len({x['stopped_sha256'] for x in data})==1 and all(a['reads']<b['reads'] for a,b in zip(data,data[1:])),
          'not a stalled shutdown with a live scheduler')
    return d,info,cmd,data

def recover(n,run):
    with (PRIVATE/'ram.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        d,info,cmd,data=validate(n,run)
        check(not (d/'interactive').exists() and ram.devices()==['xnuloader'] and
              ram.var('xnuloader','product')=='xnuloader','must have sole temporary loader ownership')
        result=ram.var('xnuloader','result')
        check(result.startswith('running '),'loader is no longer busy')
        last=d/('post-stop-%d.log'%time.time())
        check(not last.exists(),'existing readback')
        item=capture(ram.fetch('xnuloader',last,True),cmd,info)
        check(item['reads']>data[-1]['reads'] and item['stopped_sha256']==data[0]['stopped_sha256']
              and ram.var('xnuloader','result')==result,'stalled run changed')
        write_json(d/'cold-after-stall.json',dict(result=result,orderly=False,terminal_log=False,
            shutdown='WAITING_ON_QUIESCE',readbacks=data+[item],method='firmware cold reset of disposable RAM only'))
        check('OKAY' in ram.fb('xnuloader','reboot',timeout=15),'firmware declined reset')
        store_dev.watch_return(d,info)

def audit(n,d,payload,origin):
    """Retain actual telemetry even though a live read is never a final log."""
    import gnss_device as g,gnss_quality,slpi_device,passive_loc
    v=P/f'out/validated/ios-{n}'
    report=json.loads((d/'cold-after-stall.json').read_bytes())
    cmd=payload['cmdline'].rstrip(b'\0')
    check(report['orderly'] is False and report['terminal_log'] is False and
          report['result'].startswith('running ') and not (d/'kernel.log').exists() and
          not (d/'interactive-returned').exists() and (d/'returned-store.json').is_file() and
          payload['kernel']==(v/'kernel.macho').read_bytes() and payload['ramdisk']==(v/'root-device.apfs').read_bytes()
          and 'p1_quit=1' in cmd.decode().split(),'not the interrupted shutdown')
    store_dev.check_profile(d,cmd.decode());gnss_inputs.profile(cmd.decode().split())
    snapshots=sorted(d.glob('post-stop-*.log'))
    check(len(snapshots)>=3 and [capture(f.read_bytes(),cmd,origin) for f in snapshots]==report['readbacks']
          and len({x['stopped_sha256'] for x in report['readbacks']})==1 and
          all(a['reads']<b['reads'] for a,b in zip(report['readbacks'],report['readbacks'][1:])),
          'inconsistent stall record')
    files=sorted(d.glob('live-*.log'))+[d/'before-stop.log']+snapshots
    check(all(f.resolve()==f for f in files) and all(a.stat().st_mtime_ns<b.stat().st_mtime_ns
          for a,b in zip(files,files[1:])),'unsafe or reordered captures')
    raw,excluded=slpi_device.continuous(files)
    text=raw.decode('utf8','replace').replace('\r','')
    data=g.loc(text,2)
    details=dict(trial=int(n),run=d.name,orderly_return_verified=False,final_log_received=False,
         result='firmware reset after RAM shutdown stalled',last_launchd_state=report['shutdown'],
         battery_reads=[x['reads'] for x in report['readbacks']],kernel_sha256=ram.sha(payload['kernel']),
         root_sha256=ram.sha(payload['ramdisk']),coverage=dict(files=len(files),excluded=excluded,sha256=ram.sha(raw)),
         returned_store=json.loads((d/'returned-store.json').read_bytes()),
         backboardd_segv_in_capture=bool(re.search(r'com\.apple\.backboardd \[\d+\][^\n]*exited due to SIGSEGV',text)),
         passive=passive_loc.observed(text),gnss=data,**gnss_quality.paired(text,data,True))
    write_json(ROOT/f'evidence/p1/gnss-stall-{n}.json',details)
    return dict(manual_return_verified=False,loader_outcome='running-at-firmware-reset',
        cold_reset_after_stall=True,shutdown_stall_evidence='gnss-stall-'+str(n)+'.json')

if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('trial',type=int);ap.add_argument('run')
    ap.add_argument('--recover',action='store_true');a=ap.parse_args()
    if a.recover:recover(a.trial,a.run)
    else:print('RAM stall verified, battery read progress:',[x['reads'] for x in validate(a.trial,a.run)[-1]])
