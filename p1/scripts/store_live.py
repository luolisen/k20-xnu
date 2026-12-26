"""Monitor a self-started local system. No payload is sent to this loader."""
import argparse,json,re,time,os
from pathlib import Path
import ram,store_package,store_slot,offline_file,restart_route,rescue
from snapshot import ROOT,PRIVATE,check
from store_layout import board_layout,STORE,private
from store_recovery import scoped,stamp,write_json
from ios_images import digest
from ram import log

def identity(base):
    cmd=(base/'args.txt').read_text().strip()
    pair=(base/'activation.bin').read_bytes()
    return store_slot.token(pair,cmd)
def match(package,timeout=35):
    base,meta=store_package.verify(package,full=False)
    ser=ram.wait_type('xnuloader',timeout)
    check(ser=='xnuloader' and ram.var(ser,'p1-package',90)==identity(base),'wrong or missing installed package')
    return ser,ram.var(ser,'result',60)
def newrun(package):
    d=PRIVATE/'runs'/stamp();d.mkdir(mode=0o700)
    (d/'installed-package').write_text(package+'\n')
    (d/'use-var').touch()
    return d
def summary(d):
    package=(d/'installed-package').read_text().strip()
    base=store_package.location(package);meta=json.loads((base/'package.json').read_text())
    facts=offline_file.live_info(d)
    files=[p for p in d.glob('*.log') if p.name!='check.log']
    text=b'\n'.join(p.read_bytes() for p in files)
    rec=meta['record']
    def has(line):return line.encode() in text
    facts.update(package=package,slot=rec['slot'],generation=rec['generation'],
                 loader_bound=has('P1 local: bound system slot, isolated HFSX only') and
                    has(f"P1 store: exact userdata media, slot={rec['slot']} blocks={board_layout().sectors} ") and
                    has(f'P1 store: dedicated HFSX mailbox, sectors={board_layout().sectors}'),
                 automatic=has('P1 auto: embedded kernel and root, read-only local system'),
                 no_host_payload=has('P1 auto: embedded kernel and root, read-only local system') and
                     (d/'token-ok').is_file() and not has('P1 RAM: XNUP') and
                     not any((d/n).exists() for n in ('ios.xnup','smoke.xnup','local.map','lab.map')),
                 token_match=(d/'token-ok').is_file(),
                 timer_expired=has('loader_return_after expired'),audio_apr=has('adsp: THE AUDIO DSP IS UP AND LINKED'),
                 shutdown_dsp=bool(re.search(rb'adsp: the audio DSP is off:[^\n]*and TrustZone has shut it down',text)),
                 no_data_fallback=has('init: writable data setup failed'),system_crc_match=has('P1 UFS: system verified bytes=%d extents=1 crc=%x '%(rec['system_length'],rec['crc32'])),
                 bt_transport=has('raphael-bt: step 9 done:'),sim_ready=has('K20/P1 cell sim=4 slot=2'),
                 boot_method=(d/'method').read_text().strip() if (d/'method').is_file() else 'observed',
                 final_log=(d/'kernel.log').is_file())
    rows=re.findall(rb'K20/P1 radio tick=(\d+) bt=(-?\d+) en0=(\d+) up=(\d+) running=(\d+) ipv4=(\d+) bytes=(-?\d+) ioerr=(-?\d+) writes=(-?\d+) soc=(-?\d+) c=(-?\d+)',text)
    if rows:
        samples=sorted(set(tuple(map(int,x)) for x in rows))
        facts['radio']=dict(last_tick=samples[-1][0],ipv4_seen=any(x[5]>0 for x in samples),
             battery_percent=samples[-1][-2],battery_c=samples[-1][-1],highest_c=max(x[-1] for x in samples))
    facts['gl_samples']=[list(row) for row in sorted({tuple(map(int,r)) for r in re.findall(rb'hakios-gl: after (\d+) frames:[^\n]*; (\d+) errors',text)})[-4:]]
    if b'p1name: store bus=' in text:
        from settings_inputs import store_name_evidence
        facts['device_name']=store_name_evidence(text.decode('utf8','replace'))
    if store_package.camera_options(meta):
        from store_camera import runtime,sidebar_runtime
        decoded=text.decode('utf8','replace')
        facts['camera']=runtime(decoded)
        sidebar=sidebar_runtime(decoded)
        if sidebar:facts['sidebar']=sidebar
    return facts
def verify_start(r,previous=None):
    keys=('token_match','automatic','loader_bound','system_verified','system_crc_match','private_bus','mounted',
          'springboard','graphics','touch','clock')
    check(all(r[k] for k in keys) and not any(r[k] for k in ('data_error','panic','timer_expired','no_data_fallback')),
          'local boot checks failed, inspect private log')
    check(len(r['data'])==3 and r['data'][0]+1==r['data'][1] and r['data'][2]==2097189,'missing durable pattern or counter')
    if previous is not None:check(r['data'][0]==previous,'wrong boot count')
def clean_stop(r):
    io=r['io']
    check(r['final_log'] and r['orderly'] and r['clean'] and not r['panic'] and io and io['physical']==1 and
          io['checked']==io['bytes'] and min(io['bytes'],io['reads'],io['writes'],io['flushes'])>0 and not io['errors'],
          'incomplete shutdown or storage I/O, no automatic reboot')
def record(d):
    r=summary(d)
    write_json(ROOT/f'evidence/p1/store-live-{d.name}.json',r)
    log('local session evidence',d.name,'counter',r['data'],'SB',r['springboard'],'FD640',r['graphics'],'clean',r['clean'])
    return r
def observe(package,method='observed',previous=None,run=None,single=False):
    if run:
        check(re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',run),'invalid local run')
        d=PRIVATE/'runs'/run
        check(d.resolve()==d and (d/'installed-package').read_text().strip()==package and not (d/'kernel.log').exists(),'different or completed session')
    else:
        d=newrun(package)
        (d/'method').write_text(method+'\n')
    log('listening for self-started local package',package,'run',d.name)
    ser,result=match(package,155)
    (d/'token-ok').touch()
    if not result.startswith('running'):
        ram.fetch(ser,d/'binding.log',not result.startswith('returned'))
        (d/'result.txt').write_text(result+'\n')
        record(d)
        raise RuntimeError('local boot stopped; retained loader status and log')
    ram.fetch(ser,d/('loader.log' if not run else 'resumed.log'),True)
    if single:
        return record(d)
    if not (d/'interactive-start').exists():(d/'interactive-start').write_text(str(time.time())+'\n')
    try:
        age=max(0,time.time()-float((d/'interactive-start').read_text()))
        meta=json.loads((store_package.location(package)/'package.json').read_bytes())
        result,_=ram.monitor_payload(ser,d,0,7,elapsed=age,dense_start=meta.get('motion') is True)
        (d/'result.txt').write_text(result+'\n')
    finally:
        (d/'interactive').unlink(missing_ok=True)
    r=record(d)
    if result.startswith('running'):
        verify_start(r,previous)
        check(not r['final_log'] and not (d/'request-stop').exists(),'stop pending or stale record')
        (d/'detached').write_text(stamp()+'\n')
        return r
    check(result.startswith('returned'),'local kernel not idle')
    clean_stop(r);verify_start(r,previous)
    log('orderly stop complete, resting at loader')
    return r
def idle(package,allow_refused=False):
    serial,result=match(package)
    if allow_refused and result.startswith('not-started'):return serial
    check(result.startswith('returned'),'stop the mounted system and wait for orderly return')
    d=newrun(package)
    raw=ram.fetch(serial,d/'prior-stop.log')
    check(b'P1 store: clean shutdown and activation readback=1' in raw and
          b'loader: persistent stop requests orderly XNU shutdown' in raw and b'panic(cpu' not in raw,
          'shutdown evidence missing, automatic restart refused')
    return serial
def boot_again(package):
    ser=idle(package)
    check('OKAY' in ram.fb(ser,'reboot',timeout=18),'cold reboot rejected')
    time.sleep(3)
def maintenance(package):
    # If already in stock Fastboot, the user may have used the hardware keys.
    devices=ram.devices()
    check(len(devices)==1,'need one bootloader')
    if devices==['xnuloader']:
        serial=restart_route.request(idle(package,True))
    else:
        serial=ram.stock_for_boot(True)
    check(ram.from_phone(serial) and ram.var(serial,'product')=='raphael','wrong factory bootloader')
    image,_=rescue.ramdisk()
    check('OKAY' in ram.fb(serial,'boot',image,timeout=80),'temporary recovery boot failed')
    time.sleep(2);rescue.wait_recovery()
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('action',choices=['observe','status','restart','evidence','recovery','detach'])
    ap.add_argument('package');ap.add_argument('--run');ap.add_argument('--previous',type=int)
    a=ap.parse_args()
    if a.action in ('evidence','detach'):
        check(re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',a.run or ''),'run id required')
        d=PRIVATE/'runs'/a.run
        check(d.resolve()==d and (d/'installed-package').read_text().strip()==a.package,'different run')
        r=summary(d)
        if a.action=='detach':
            verify_start(r,a.previous)
            check((d/'interactive').is_file() and not r['final_log'] and not (d/'request-stop').exists(),
                  'not an active monitor')
            os.kill(int((d/'interactive').read_text()),0)
            (d/'request-detach').touch(exist_ok=False)
            log('monitor detach requested, no shutdown',d.name)
        else:print(json.dumps(r,indent=2))
        return
    lock=scoped()
    if a.action=='recovery':
        maintenance(a.package)
        check(rescue.verify_recovery(a.package)['boot_matches_package']==a.package,'boot mismatch')
        return
    if a.action=='restart':boot_again(a.package)
    r=observe(a.package,'cold-reset' if a.action=='restart' else 'observed',a.previous,a.run,a.action=='status')
    print(json.dumps(r,indent=2))
if __name__=='__main__':main()
