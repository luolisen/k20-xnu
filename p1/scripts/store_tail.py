"""An explicitly requested cold restart of the SAME installed system only.

The old USB monitor could issue oem log as XNU returned, overwriting the
staged log with the loader's 32 KiB console. Preserve the incomplete record.
Require the post-unmount USB acknowledgement and all normal media checks.
No maintenance, slot change, RAM boot or direct storage access here.
"""
import argparse,json,re,tempfile,time
from pathlib import Path
from snapshot import check,PRIVATE,ROOT
from store_recovery import scoped,write_json
import ram,store_live as live,store_dev

LIVE=b'\n== KERNEL LOG (the kernel is still running) ==\n'
FINAL=b'\n== KERNEL LOG ==\n'
ACK=re.compile(rb'kernel returned: log at [0-9a-f]+, ([1-9][0-9]*) bytes\n'
    rb'P1 store: clean shutdown and activation readback=1\n'
    rb'P1 power: host=1 ack=1 action=0\n'
    rb'P1 store: reads=(\d+) writes=(\d+) bytes=(\d+) flushes=(\d+) errors=(\d+) checked=(\d+) physical=(\d+)\n')
def verify(raw,before,result,r):
    live.verify_start(r)
    check(r['final_log'] and r['clean'] and r['no_host_payload'] and not r['orderly'] and
          len(raw)==32767 and raw.count(FINAL)==before.count(LIVE)==1 and
          not any(x in raw+before for x in (b'panic(cpu',b'THE KERNEL ',b'EARLY KERNEL EXCEPTION',
              b'== END OF LOG ==',b'orderly shutdown returned',b'K20/P1 data failure',b'P1 RAM: XNUP')),
          'not a truncated, clean installed console')
    prev,body=before.split(LIVE)
    header,partial=raw.split(FINAL)
    check(header.startswith(prev) and len(partial)>=4096 and body.startswith(partial) and
          prev.count(b'P1 local: bound system slot, isolated HFSX only')==1 and
          b'P1 auto: embedded kernel and root, read-only local system' in prev and
          b'P1 store: dedicated HFSX mailbox' in prev and
          b'P1 power:' not in prev and b'kernel returned:' not in prev and
          (b'K20/P1 store PASS prior=%d boot=%d bytes=%d fsync=1' % tuple(r['data'])) in body,
          'different boot or missing fsync witness')
    ack=ACK.fullmatch(header[len(prev):])
    check(ack and result=='returned '+ack[1].decode()+' 0' and
          int(ack[1])>=len(body)>len(partial),'missing post-unmount acknowledgement or wrong result')
    reads,writes,n,flushes,errors,checked,physical=map(int,ack.groups()[1:])
    check(min(reads,writes,n,flushes)>0 and errors==0 and n==checked and physical==1 and
          r['io']==dict(reads=reads,writes=writes,bytes=n,flushes=flushes,errors=errors,checked=checked,physical=physical),
          'storage readback incomplete')
    return dict(result=result,console_bytes=len(raw),console_sha256=ram.sha(raw),
                before_sha256=ram.sha(before),matching_kernel_prefix=len(partial),loader_usb_ack=True,
                io=r['io'],kernel_tail_recovered=False,orderly_banner_observed=False)
def run(run,restart):
    check(re.fullmatch(r'\d{8}T\d{6}Z',run),'invalid run')
    d=PRIVATE/'runs'/run
    check(d.resolve()==d and all((d/name).is_file() and not (d/name).is_symlink() for name in
         ('request-stop','interactive-returned','use-var','installed-package','before-stop.log','result.txt',
          'token-ok','kernel.log')) and not any((d/name).exists() for name in
         ('interactive','request-detach','interrupt-camera','ios.xnup','from-store.json','local.map','lab.map')),
          'not a completed host stop')
    package=(d/'installed-package').read_text().strip()
    state=store_dev.last(package)
    record=ROOT/f'evidence/p1/store-live-{run}.json'
    r=live.summary(d)
    check(json.loads(record.read_bytes())==r and r['boot']==run and r['package']==package,'record changed')
    result=(d/'result.txt').read_text().strip()
    raw=(d/'kernel.log').read_bytes()
    doc=verify(raw,(d/'before-stop.log').read_bytes(),result,r)
    last=max(d.glob('live-*.log'),key=lambda p:int(p.stem[5:]))
    check(last.read_bytes()==raw and (d/'request-stop').stat().st_mtime<=last.stat().st_mtime,
          'no late live-read witness')
    ser,status=live.match(package)
    check(status==result and ram.devices()==[ser],'different loader')
    with tempfile.TemporaryDirectory(dir=PRIVATE) as t:
        check(ram.fetch(ser,Path(t)/'console.log')==raw and live.match(package)==(ser,result),
              'return console changed')
    doc.update(boot=run,package=package,operation=state['operation'],counter=r['data'][1],
               original_record_sha256=ram.sha(record.read_bytes()),same_staged_console=True)
    ram.log('verified installed post-unmount acknowledgement and media',doc)
    if not restart:return
    path=ROOT/f'evidence/p1/store-tail-{run}.json'
    check(not path.exists(),'restart already recorded')
    write_json(path,doc)
    check(ram.devices()==[ser] and live.match(package)==(ser,result),'loader changed')
    check('OKAY' in ram.fb(ser,'reboot',timeout=18),'cold reboot rejected')
    time.sleep(3)
    live.observe(package,'cold-after-console-truncation',previous=r['data'][1])
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run',required=True)
    p.add_argument('--restart-installed',action='store_true')
    args=p.parse_args()
    with scoped():run(args.run,args.restart_installed)
