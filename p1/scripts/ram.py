#!/usr/bin/env python3
"""Raphael RAM boot. Interactive iOS stays up until explicitly stopped. No flash operations."""
import json,os,re,subprocess,sys,time,fcntl,hashlib,argparse,zlib
from pathlib import Path
from datetime import datetime,timezone
from snapshot import check,identity,adbtext,PRIVATE,PARTS
from pack_ram import P,S,sha,unpack_xnup,verify_boot,inputs
PRE=PRIVATE/'pre-p1'
def log(*items): print(datetime.now(timezone.utc).strftime('%H:%M:%SZ'),*items,flush=True)
def run(cmd,timeout):
    try:
        r=subprocess.run(cmd,timeout=timeout,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        text=r.stdout.decode(errors='replace').strip()
    except subprocess.TimeoutExpired: raise RuntimeError(f'{Path(cmd[0]).name} timeout after {timeout}s') from None
    if r.returncode:
        reason=re.search(r'(?:FAILED|error:)(.{0,160})',text)
        raise RuntimeError((reason[0] if reason else 'command failed')+' (exit '+str(r.returncode)+')')
    return text
def devices():
    lines=run(['fastboot','devices'],6).splitlines()
    return [l.split()[0] for l in lines if l.strip() and len(l.split())>1 and l.split()[1]=='fastboot']
def adb_up():
    try: return run(['adb','-d','get-state'],4)=='device'
    except RuntimeError: return False
def fb(serial,*args,timeout=12):
    allowed={'getvar','reboot','boot','oem','stage','get_staged'}
    check(args[0] in allowed,'invalid operation')
    if args[0]=='oem': check(args[1] in ('log','memmap','run','stop','screenshot','ramdisk','selftest','recording','p1data','p1-fastboot','p1-preview','p1buzz'),'unexpected oem command')
    return run(['fastboot','-s',serial,*map(str,args)],timeout)
def var(serial,name,timeout=10):
    text=fb(serial,'getvar',name,timeout=timeout)
    m=re.search(r'(?:^|\s)'+re.escape(name)+r':\s*([^\r\n]*)',text)
    check(m is not None,'no value for '+name)
    return m[1].strip()
def wait_type(kind,seconds):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        found=devices()
        check(len(found)<=1,'more than one fastboot target')
        if found:
            try:
                product=var(found[0],'product',4)
            except RuntimeError:
                time.sleep(1);continue
            if product==kind: return found[0]
            check(product in ('raphael','xnuloader'),'different fastboot target')
        elif kind=='xnuloader' and adb_up():
            raise RuntimeError('returned to Android before loader responded')
        time.sleep(0.8)
    raise RuntimeError('timed out waiting for '+kind)
def trusted_boot(mode):
    d=P/'out/ram'/mode
    boot=d/'boot.img'; data=boot.read_bytes(); xn=(d/'xnup.bin').read_bytes()
    check(sha(data)==json.loads((d/'components.json').read_text())['boot.img']['sha256'],'image changed')
    shim,fd,dtb,rd=inputs(mode)
    verify_boot(data,shim,fd,dtb,xn,rd)
    check(unpack_xnup(xn)['loader.efi']==(S/'build/artifacts/loader.efi').read_bytes(),'stale loader')
    return boot
def backups_ok():
    for path,manifest in [(PRE,json.loads((PRE/'snapshot.json').read_text())['files']),(PRE/'gpt',json.loads((PRE/'gpt/manifest.json').read_text()))]:
        expected=({'live.dtb'}|{k+'.img' for k in PARTS}) if path==PRE else {
            'sd'+disk+'-'+side+'.bin' for disk in 'abcdef' for side in ('head','tail')}
        check(set(manifest)==expected,'incomplete recovery set')
        for name,rec in manifest.items():
            check((path/name).is_file() and not (path/name).is_symlink(),'invalid recovery file')
            check(sha((path/name).read_bytes())==(rec if isinstance(rec,str) else rec['sha256']),'invalid recovery copy: '+name)
def from_phone(serial):
    return sha((serial+'\n').encode())==(PRE/'.target').read_text()
def android_preflight():
    check(not devices() and identity()==(PRE/'.target').read_text(),'device mismatch')
    backups_ok()
    stats=adbtext('dumpsys battery')
    charge=int(re.search(r'level: (\d+)',stats)[1]);temp=int(re.search(r'temperature: (\d+)',stats)[1])
    check(charge>=40 and 50<=temp<420,'battery condition')
    check(adbtext('getprop sys.boot_completed')=='1','Android is not ready')
    log('Android raphael, backup checks passed, battery',charge,'%, temperature',temp/10,'C')
    serial=run(['adb','-d','get-serialno'],4)
    check(from_phone(serial),'ADB USB identity mismatch')
    return serial
def stock_for_boot(resume=False):
    if resume:
        backups_ok()
        stock=wait_type('raphael',8)
        check(from_phone(stock),'stock bootloader USB identity mismatch')
    else:
        serial=android_preflight()
        log('entering unlocked Android bootloader')
        run(['adb','-d','reboot','bootloader'],15)
        stock=wait_type('raphael',100)
        check(stock==serial,'bootloader USB serial changed')
    log('stock fastboot product=raphael')
    return stock
def enter(mode,resume=False):
    image=trusted_boot(mode)
    stock=stock_for_boot(resume)
    log('RAM boot',sha(image.read_bytes()))
    msg=fb(stock,'boot',image,timeout=55)
    check('OKAY' in msg,'fastboot did not acknowledge boot')
    log('fastboot boot acknowledged, waiting for a separate loader response')
    time.sleep(1.2)
    serial=wait_type('xnuloader',145)
    check(serial=='xnuloader','unexpected RAM loader serial')
    log('loader product=xnuloader version='+var(serial,'version'),'screen='+var(serial,'screen'))
    return serial
def fetch(serial,dest,live=False):
    if live: fb(serial,'oem','log')
    fb(serial,'get_staged',dest,timeout=50)
    check(dest.stat().st_size>0,'empty loader log')
    return dest.read_bytes()
def log_highlights(raw):
    for line in raw.decode('utf-8','replace').replace('\r','').splitlines():
        if re.search(r'^(== XNULOADER|P1 RAM|P1 UFS:|platform raphael|display [0-9]|usb: started|K20/P1|phys window |largest free block |kernel returned:|returned \d|panic\(cpu|no .*payload|no kernel|unexpected kernel|--- loader_return_after|Darwin Kernel Version|result )',line):
            log(line[:180])
def ready(serial,dest):
    fb(serial,'oem','memmap')
    raw=fetch(serial,dest/'loader.log',True);log_highlights(raw)
    check(b'platform raphael' in raw and b'usb: started' in raw and b'P1 RAM:' in raw,'loader/platform mismatch')
    check(var(serial,'screen').split()[:2]==['1080','2340'],'unexpected display mode')
    if b'oem p1-fastboot' in (S/'build/artifacts/loader.efi').read_bytes():
        value=var(serial,'p1-restart')
        check(re.fullmatch(r'normal|clear|bootloader|occupied(?:-[a-f0-9]{8})?|pon2-[a-f0-9]{2}|unavailable',value),'invalid restart field')
        (dest/'restart-state').write_text(value+'\n')
def screenshot(serial,dest):
    w,h,stride=map(int,var(serial,'screen').split()[:3])
    check((w,h,stride)==(1080,2340,4320),'unexpected Raphael framebuffer')
    try:
        fb(serial,'oem','screenshot',timeout=10)
    except RuntimeError as err:
        if 'scanout changed during snapshot' not in str(err):raise
        fb(serial,'oem','p1-preview',timeout=10)
        w,h,stride=w//4,h//4,stride//4
        log('stable preview requested at',w,h)
    raw=dest.with_suffix('.bgra')
    fb(serial,'get_staged',raw,timeout=35)
    check(raw.stat().st_size==h*stride,'short screen readback')
    subprocess.run(['ffmpeg','-v','error','-nostdin','-f','rawvideo','-pixel_format','bgr0',
                    '-video_size',f'{w}x{h}','-i',raw,'-frames:v','1','-update','1',dest],check=True,timeout=20)
    check(dest.read_bytes().startswith(b'\x89PNG'),'failed to export framebuffer')
    raw.unlink()
def user_screen_target(dest):
    # Manual only. The one USB owner finishes a queued join before it reads
    # the framebuffer. The join helper never types a passphrase into the UI.
    def regular(f):return (dest/f).is_file() and not (dest/f).is_symlink()
    front=regular('front-preview') and (dest/'front-preview').read_bytes()==b's5k3t2\n' and regular('camera-watch')
    compass=regular('slpi-survey') and (dest/'slpi-survey').read_bytes() in (b'8\n',b'9\n',b'10\n') and not any(
        (dest/f).exists() for f in ('account-panel','catalog','manual-sign-in','ram-join','front-preview','audio-probe'))
    if (dest/'account-panel').exists() and (dest/'manual-sign-in').exists():return False
    return (regular('from-store.json') and (regular('audio-probe') or front or compass) and
            not any((dest/f).exists() for f in ('installed-package','use-var','lab.map','request-stop',
                'results.json','candidate.json','interactive-returned')))

def buzz_target(dest):
    return (user_screen_target(dest) and (dest/'gnss').is_file() and not (dest/'gnss').is_symlink()
        and (dest/'gnss').read_bytes() in (b'loc-v02-buzz\n',b'loc-v02-core\n') and
        (dest/'slpi-survey').read_bytes()==b'10\n' and (dest/'interactive').is_file())

def user_buzz(serial,dest):
    flag=dest/'request-buzz'
    if not flag.is_file() or flag.is_symlink() or not buzz_target(dest):return
    age=time.time()-flag.stat().st_mtime
    flag.unlink()
    if not 0<=age<=6 or serial!='xnuloader' or var(serial,'p1buzz',3)!='ready':
        log('inactive or expired ERM request');return
    if (dest/'request-stop').exists():return
    answer=fb(serial,'oem','p1buzz',timeout=4)
    check('OKAY' in answer,'haptic request not acknowledged')
    log('USB haptic request acknowledged, check P1buzz completion')

def user_screen(serial,dest):
    """Consume one recent manual request on the same USB owner as log reads."""
    flag=dest/'request-screen'
    if not flag.is_file() or flag.is_symlink() or not user_screen_target(dest):return
    age=time.time()-flag.stat().st_mtime
    flag.unlink()
    if not 0<=age<=6:
        log('expired manual screen request');return
    path=dest/('screen-user-'+datetime.now(timezone.utc).strftime('%H%M%S%f')+'.png')
    deadline=time.monotonic()+4
    for _ in range(6):
        if time.monotonic()>deadline or (dest/'request-stop').exists():break
        try:
            screenshot(serial,path)
            log('manual screen',path.name);return
        except RuntimeError as e:
            if 'scanout changed during snapshot' not in str(e):raise
    log('no stable frame in manual request')

def run_payload(serial,payload,dest,seconds,interval=5,shots=(),*,dense_start=False):
    check(var(serial,'product')=='xnuloader' and serial=='xnuloader','need RAM loader')
    check(0<payload.stat().st_size<=0x3f00000,'XNUP exceeds loader limit')
    log('stage',payload.name,sha(payload.read_bytes()))
    fb(serial,'stage',payload,timeout=80)
    # From this point an interrupted host process cannot assume that the phone
    # is idle. Even a timeout sending 'run' might mean it is already running.
    if not seconds:(dest/'interactive-start').write_text(str(time.time())+'\n')
    fb(serial,'oem','run',timeout=15)
    log('kernel start requested')
    return monitor_payload(serial,dest,seconds,interval,shots,dense_start=dense_start)
def monitor_payload(serial,dest,seconds,interval,shots=(),elapsed=0,*,dense_start=False):
    from camera_stop import StopGuard
    guard=StopGuard()
    guard_notice=False
    installed=(dest/'installed-package').is_file()
    guarded=installed or (dest/'from-store.json').is_file()
    passive=(dest/'camera-watch').is_file()
    if guarded and elapsed:
        for path in sorted(dest.glob('live-*.log'),key=lambda p:int(p.stem[5:])):
            guard.observe(path.read_bytes())
    begin=time.monotonic()-elapsed
    deadline=begin+seconds+65 if seconds else None
    stop_sent=False
    if not seconds:
        (dest/'interactive').write_text(str(os.getpid())+'\n')
        log('no test timeout, to request a clean return use ram.py stop --run',dest.name)
    association=None
    if (dest/'ram-join').is_file():
        import wifi_join
        check(not seconds and not installed and not shots and serial=='xnuloader','only an interactive RAM session')
        association=wifi_join.Monitor(dest)
    next_log=begin+2
    shots=list(shots)
    result='unknown'
    while deadline is None or time.monotonic()<deadline:
        # A burst of service startup messages can replace the complete ring
        # in less than six seconds on a fresh HFSX. Keep whole-second file
        # names and the normal long-running/stop protocol after this window.
        dense=dense_start and time.monotonic()-begin<125 and not stop_sent
        time.sleep(1 if dense else 2)
        try:
            if serial not in devices():
                if adb_up(): break
                continue
            result=var(serial,'result',120 if result=='unknown' and (dest/'local.map').is_file() else 9)
            if result and not result.startswith('running'): break
            # An idle xnuloader handles "oem log" by overwriting the staged
            # return log with its 32767-byte console. Once stop was requested
            # only poll result. Shutdown may finish between any two commands.
            if stop_sent:continue
            # During manual account entry query the loader's run state only.
            # Do not ask for live logs, screenshots or additional network actions.
            if (dest/'account-panel').is_file() and (dest/'manual-sign-in').is_file():
                (dest/'request-screen').unlink(missing_ok=True)
                if not (dest/'request-stop').exists():continue
            current=None
            if association and not stop_sent and not (dest/'request-stop').exists():
                rc=association.poll()
                if rc is not None:log('RAM association transport rc',rc)
            if not seconds and not stop_sent and not installed and (dest/'request-buzz').exists():
                user_buzz(serial,dest)
            if not seconds and not stop_sent and not installed and (dest/'request-screen').exists():
                user_screen(serial,dest)
            if not seconds and not stop_sent and (dest/'request-stop').is_file():
                check(var(serial,'product')=='xnuloader','not the test loader')
                may_stop=True
                if guarded and not (dest/'interrupt-camera').exists():
                    current=fetch(serial,dest/'before-stop.log',True)
                    may_stop=guard.ready(current,time.monotonic())
                    if not may_stop:
                        if not guard_notice:
                            log('checking live camera and touch activity before shutdown')
                            guard_notice=True
                    else:log('camera idle and no new touch in consecutive live samples')
                if may_stop:
                    fb(serial,'oem','stop')
                    stop_sent=True
                    log('requested manual kernel return')
                    continue
            if (not seconds and not stop_sent and (dest/'installed-package').is_file() and
                    (dest/'request-detach').is_file() and result.startswith('running')):
                # A host-only operation. Leave the mounted system and its USB
                # state untouched so a later monitor can attach to the boot.
                (dest/'request-detach').unlink()
                log('leaving verified local iOS running')
                return result,b''
            if shots and time.monotonic()-begin>=shots[0] and (not seconds or time.monotonic()-begin<seconds-4):
                shots.pop(0)
                name=dest/('screen-%04d.png'%round(time.monotonic()-begin))
                screenshot(serial,name)
                log('screen',name.name)
            if time.monotonic()>=next_log and (not seconds or time.monotonic()-begin<seconds-1):
                stamp=round(time.monotonic()-begin)
                path=dest/f'live-{stamp:04d}.log'
                if current is None:
                    raw=fetch(serial,path,True)
                    if guarded:guard.observe(raw)
                else:
                    raw=current
                    path.write_bytes(raw)
                log('live',stamp,'s',len(raw),'bytes')
                # A live preview can wrap the 1 MiB tail in less than 20 s.
                # Keep passive diagnostics frequent after the startup window.
                delay=4 if passive else (6 if association else (max(interval,20) if not seconds and stamp>240 else interval))
                next_log=time.monotonic()+(0 if dense else delay)
                if not seconds and stamp>420:
                    # Keep bring-up, recent history and checkpoints. Bound laptop disk usage.
                    old=sorted((p for p in dest.glob('live-*.log') if int(p.stem[5:])>240),key=lambda p:int(p.stem[5:]))
                    # A 24-request RAM Wi-Fi run spans at least eight minutes.
                    # Retain the full probe window even when DNS times out.
                    # Retain the complete initial foreground session even if the user
                    # takes over and records for several minutes. Still bounded on disk.
                    keep=640 if (dest/'front-preview').is_file() else 160 if association or (dest/'gnss').is_file() else 32
                    for p in old[:-keep]:p.unlink()
        except RuntimeError as e:
            log('transient USB query',str(e)[:160])
    if association:association.close()
    log('loader result',result)
    check(serial in devices(),'RAM console disconnected, inspect last live log')
    if seconds and result.startswith('running'):
        fb(serial,'oem','stop')
        time.sleep(3)
        result=var(serial,'result',10)
    if not seconds and result.startswith('returned'):(dest/'interactive-returned').touch()
    try: raw=fetch(serial,dest/'kernel.log')
    except RuntimeError:
        # Retry upload, never restage a completed or hung kernel's log.
        raw=fetch(serial,dest/'kernel.log')
    log_highlights(raw)
    return result,raw
def stage_system(serial,dest,system):
    check(serial=='xnuloader' and var(serial,'product')=='xnuloader','RAM console required')
    hdr=(S/'xnuloader/loader.c').read_text()
    def constant(n):
        return int(re.search(r'^#define\s+'+n+r'\s+(0x[0-9a-fA-F]+)',hdr,re.M)[1],16)
    free=[(int(a,16),int(b,16)) for a,b in re.findall(r'\b([a-f0-9]+) - ([a-f0-9]+)  type 7 ',(dest/'loader.log').read_text())]
    check(free,'no verified free RAM')
    window=min(max(b-a for a,b in free),constant('MAX_MEM_SIZE'))
    size=system.stat().st_size
    check(size<=min(0xffffffff,window-constant('RESIDENT_RD_OFFSET')-constant('RESIDENT_RD_RESERVE')),'system exceeds RAM window')
    fb(serial,'oem','ramdisk')
    check(int(var(serial,'max-download-size'),0)>=size,'loader did not arm resident area')
    begin=time.monotonic();log('uploading verified system to RAM',size,'bytes')
    msg=fb(serial,'stage',system,timeout=1100)
    check('OKAY' in msg,'system transfer not acknowledged')
    log('resident transfer acknowledged',round(time.monotonic()-begin,1),'s')
def ios_args(seconds,cpus,small,profile,vbl,bt,camera,scale,record,compat,af,front,fast_bt,ipa):
    args=(f'loader_return_after={seconds} ' if seconds else '')+f'epoch={int(time.time())} sb_delay=8 gic_timer_irq=19 bootcpu=7 cpus={cpus} ufs=0 ufs_write=0 modem=0 adsp=0 wifi=0'
    if small.name in ('root-radio.apfs','root-combined.apfs','root-device.apfs','root-field.apfs','root-store.apfs','root-audio.apfs','root-settings.apfs','root-camcycle.apfs','root-camgesture.apfs','root-camwatch.apfs','root-camfront.apfs'):
        args=args.replace('ufs=0 ufs_write=0','ufs=2 ufs_write=0 p1_rmtfs=1').replace('wifi=0','wifi=1 wifi_loud=1 wifi_bdf=bd_f11cn.bin wifi_file=0 wifi_wait=10 wifi_listen=15')
    if profile in ('input','graphics','panel','perf'):args+=' touchscreen=1 buttons=1 fb_scan=1'
    # -v writes the console directly over SpringBoard even once the display has flipped.
    # Kernel and userland diagnostics remain available over the loader's live USB channel.
    args+=(' cpufreq=1 gpu=1' if profile in ('graphics','panel','perf') else ' gpu=0')
    if profile in ('panel','perf'):args+=' battery=1 chg=0 backlight=1 backlight_readback=1'
    if profile=='perf':args+=' touch_lat=1'
    if small.name=='root-metal.apfs':args+=' raphael_metal=1'
    if vbl:args+=' ca_vbl=1'
    if bt: args+=f' btr={bt} btprep=1'
    if compat: args+=' bvs=1'
    if fast_bt: args+=' btbaud=3'
    if ipa: args+=f' ipa_preboot={ipa}'
    if camera: args+=f' cam={camera}'
    if camera==5: args+=' cam_session=1'
    if af: args+=f' cam_af={af}'
    if front: args+=f' cam_front_probe={min(front,2)}'
    if front==3: args+=' cam_front_shot=1 cam_front_motor=0'
    if scale==2: args+=' fbscale=2'
    if record: args+=' rec_secs=18 rec_start=41 rec_step=6 rec_mb=192'
    return args
def adaptive_args(args):
    fields=args.split()
    check(fields.count('cpufreq=1')==1 and 'gpu=1' in fields and 'cpus=7' in fields and
          not any(k.startswith('power_policy=') for k in fields),'need Raphael seven-core graphics profile')
    return args.replace('cpufreq=1','cpufreq=3 power_policy=1')

def hall_watch_args(args,dest):
    p=dest/'hall-watch'
    if not p.exists() and not p.is_symlink():return args
    import tavil_wake
    fields=args.split()
    check(p.is_file() and not p.is_symlink() and p.read_bytes()==b'passive\n' and
          tavil_wake.retracted_profile(fields) and all(fields.count(v)==1 for v in
          ('p1_join=1','ufs_write=0','p1_rmtfs=1','modem=0','p1_slim=7','adsp=1','sound=4')) and
          not any(x.startswith(('p1_hobs=','p1_bus=','var_hfs=','loader_return_after=')) for x in fields) and
          len(fields)==len({x.split('=')[0] for x in fields}),'unverified passive front observer')
    return args+' p1_hobs=1'

def wifi_firmware_args(args,dest):
    """Leave the radio's PDEV power alone only in a verified, opt-in RAM comparison."""
    marker=dest/'wifi-fw-power'
    if not marker.exists() and not marker.is_symlink():return args
    tokens=args.split()
    check(marker.is_file() and not marker.is_symlink() and marker.read_bytes()==b'auto\n' and
          all((dest/k).is_file() for k in ('ram-join','from-store.json','audio-probe')) and
          all(tokens.count(x)==1 for x in ('wifi=1','wifi_file=0','p1_join=1','ufs_write=0','ipa_preboot=2','modem=0')) and
          not any(x.startswith(('wifi_tx_auto=','var_hfs=','p1_bus=','loader_return_after=')) for x in tokens),
          'need a RAM-only Wi-Fi session for the power comparison')
    return args+' wifi_tx_auto=1'

def wifi_width_args(args,dest):
    """Opt-in, RAM only. Keep the installed channel policy and AP unchanged."""
    if not (dest/'wifi-20').is_file():return args
    parts=args.split()
    check((dest/'ram-join').is_file() and (dest/'from-store.json').is_file() and
          (dest/'wifi-20').read_bytes()==b'20\n' and
          all(parts.count(k)==1 for k in ('wifi=1','wifi_loud=1','p1_join=1','ufs_write=0','ipa_preboot=2','modem=0')) and
          not any(k.startswith(('wifi_wide=','var_hfs=','p1_bus=','loader_return_after=')) for k in parts),
          '20 MHz comparison requires a temporary Wi-Fi run')
    return args+' wifi_wide=0'

def ios(serial,dest,seconds,cpus,images,profile,vbl=False,bt=0,camera=0,scale=3,record=False,compat=False,af=0,front=0,fast_bt=False,ipa=0):
    from ios_images import make_payload
    system,small=images
    cache=dest/'local.map' if (dest/'local.map').is_file() else None
    if not cache:stage_system(serial,dest,system)
    else:log('loading system from verified local UFS file')
    args=ios_args(seconds,cpus,small,profile,vbl,bt,camera,scale,record,compat,af,front,fast_bt,ipa)
    if (dest/'adaptive-power').exists():args=adaptive_args(args)
    if (dest/'ram-join').is_file():
        check(small.name=='root-audio.apfs' and (dest/'from-store.json').is_file() and not seconds and
              not (dest/'lab.map').exists() and not record,'temporary Wi-Fi test required')
        args+=' p1_join=1'
        if (dest/'radio-pages').is_file() or (dest/'catalog').is_file():
            check(profile=='panel' and camera==5 and 'touch_lat=1' not in args,'guarded panel only')
            if (dest/'catalog').is_file():
                import catalog
                args=catalog.private_args(args,S/'build/artifacts/kernel.macho')
            else:args+=' touch_lat=1 p1_ui_guard=1'
    args=wifi_firmware_args(wifi_width_args(args,dest),dest)
    if (dest/'loader-floor').exists():args=adaptive_args(args).replace(' power_policy=1','')
    if (dest/'guarded-cycle').is_file():
        check(small.name=='root-camcycle.apfs' and 'touch_lat=1' in args.split() and camera==5 and
              (dest/'from-store.json').is_file() and not (dest/'kernel-from-store').exists(),'guarded scripted preview only')
        args+=' p1_ui_guard=1'
    gsi=[i for i,name in enumerate(('gsi-nop','gsi-pairs','gsi-tables'),1) if (dest/name).is_file()]
    if gsi:
        check(ipa==5 and small.name=='root-device.apfs' and not camera and not (dest/'lab.map').exists(),'isolated command ring only')
        check(len(gsi)==1,'ambiguous GSI profile')
        args+=' p1_gsi='+str(gsi[0])
    if (dest/'hall-probe').exists():
        stage=(dest/'hall-probe').read_text().strip()
        check(camera==5 and ((stage in (*tuple('123456789'),'11','12','13','14') and not front) or
              (stage in ('3','10') and front==3)),
              'unsafe hall profile')
        args+=' cam_hall='+stage
        if stage=='14':
            import front_top
            args=front_top.args(args,dest,small)
        if stage=='13':
            import front_return
            args=front_return.args(args,dest,small)
        if stage=='12':
            import oem_lift
            args=oem_lift.cycle_args(args,dest,small)
        if front:
            import tavil_wake
            check((tavil_wake.retracted_profile(args.split()) or tavil_wake.sequenced_profile(args.split()))
                  and small.name=='root-audio.apfs' and
                  (dest/'slim-probe').read_text()=='7\n','requires a retracted, shared front profile')
            if stage=='10':
                check((dest/'front-wake').read_bytes()==b'park-139\n' and (dest/'ram-join').is_file()
                      and 'p1_join=1' in args.split() and 'ufs_write=0' in args.split() and
                      not (dest/'hall-watch').exists(),'missing commissioning opt-in')
    if (dest/'rear-warmup').is_file():
        count=int((dest/'rear-warmup').read_text())
        check(small.name in ('root-camcycle.apfs','root-camgesture.apfs','root-camwatch.apfs','root-camfront.apfs') and camera==5 and not front
              and 4<=count<=8 and (dest/'from-store.json').exists(),'invalid rear warmup trial')
        args+=f' cam_warmup={count}'
    if (dest/'front-preview').is_file():
        import front_preview
        args=front_preview.args(args,dest,small)
    joint_av=(dest/'camera-mic').is_file()
    if joint_av:
        check(small.name=='root-camfront.apfs' and (dest/'camera-mic').read_bytes()==b'rear-10\n' and
              (dest/'front-preview').is_file() and (dest/'rear-warmup').is_file() and
              (dest/'audio-probe').read_bytes()==b'1 4\n' and (dest/'slim-probe').read_bytes()==b'10\n' and
              (dest/'camera-watch').is_file() and (dest/'rtc-boot').is_file(),'invalid camera microphone trial')
    if (dest/'audio-probe').exists():
        dsp,sound=map(int,(dest/'audio-probe').read_text().split())
        check((small.name=='root-audio.apfs' or joint_av) and dsp in (1,2,7,9,11) and sound in (0,1,2,4) and
              (dsp in (1,11) or not sound),'bad audio probe')
        args=args.replace(' adsp=0 ',f' adsp={dsp} ')
        if sound:args+=f' sound={sound}'
        if sound==4:args+=' sound_below=240 sound_gain=0'
    if (dest/'slim-probe').is_file():
        level=(dest/'slim-probe').read_text()
        check(level in ('1\n','2\n','3\n','4\n','5\n','6\n','7\n','8\n','9\n','10\n') and (dest/'from-store.json').is_file() and
              (dest/'audio-probe').is_file() and (small.name=='root-audio.apfs' or joint_av) and
              'adsp=1' in args.split() and 'ipa_preboot=2' in args.split() and 'modem=0' in args.split() and
              not seconds and not (dest/'lab.map').exists(),'wrong SLIMbus profile')
        if level in ('4\n','5\n','6\n','7\n','8\n','9\n','10\n'):
            import tavil_wake
            observed=level=='7\n' and (tavil_wake.retracted_profile(args.split()) or
                                       tavil_wake.sequenced_profile(args.split()))
            check(cache and 'ufs_write=0' in args.split() and not (dest/'kernel-from-store').exists()
                  and not (dest/'use-var').exists() and (not (dest/'hall-probe').exists() or observed)
                  and 'p1_slim=' not in args and 'mic=' not in args,'NGD requires temporary data and kernel')
        if level.strip()=='7':
            import tavil_wake
            tavil_wake.camera_profile(args.split())
            check(not any(x.startswith(('mic=','p1_bus=','var_hfs=')) for x in args.split()),
                  'wrong audio service or storage profile')
        if level in ('8\n','9\n','10\n'):
            if level=='10\n':
                import mic_service
                if joint_av:
                    args+=' p1_av=1'
                    mic_service.camera_args(args.split())
                else:mic_service.isolated(args.split())
            else:
                import tavil_capture
                tavil_capture.isolated(args.split())
            exclude=('hall-watch','ram-join','from-top','front-cycle','retract-only','record-library','hall-probe')
            if not joint_av:exclude+=('front-preview','rear-warmup')
            check(not any((dest/k).exists() for k in exclude),'mixed clock profile')
        args+=' p1_slim='+level.strip()
    args=hall_watch_args(args,dest)
    if (dest/'slpi-survey').is_file():
        import slpi_inputs
        value=(dest/'slpi-survey').read_bytes()
        check(value in (b'1\n',b'2\n',b'3\n',b'4\n',b'5\n',b'6\n',b'7\n',b'8\n',b'9\n',b'10\n') and (dest/'from-store.json').is_file() and
              small.name=='root-device.apfs' and cache and (dest/'rtc-boot').is_file() and
              not any((dest/k).exists() for k in ('lab.map','kernel-from-store','use-var','camera-watch','audio-probe','nfc-probe')),
              'unexpected sensor run')
        args+=' p1_slpi='+str(int(value))
        if value in (b'9\n',b'10\n'):
            check(args.split().count('adsp=0')==1,'ambiguous audio selection')
            args=args.replace(' adsp=0 ',' adsp=1 ')+' sound=4 sound_below=240 sound_gain=0'
        if (dest/'gnss').is_file():
            import gnss_inputs
            selection=(dest/'gnss').read_bytes()
            check(selection in (b'loc-v02-ram\n',b'loc-v02-standalone\n',b'loc-v02-joint\n',b'loc-v02-imu\n',b'loc-v02-feel\n',b'loc-v02-buzz\n',b'loc-v02-core\n',b'loc-v02-passive\n') and int(value)==10,'wrong GNSS marker')
            args+={b'loc-v02-ram\n':' p1_gnss=1',b'loc-v02-standalone\n':' p1_gnss=2 haptic=1 torch=1',
                b'loc-v02-joint\n':' p1_gnss=2 haptic=4 torch=3 torch_max_s=5',
                b'loc-v02-imu\n':' p1_gnss=2 haptic=6 torch=3 torch_max_s=5',
                b'loc-v02-feel\n':' p1_gnss=2 haptic=7 torch=3 torch_max_s=5',
                b'loc-v02-buzz\n':' p1_gnss=2 haptic=8 torch=3 torch_max_s=5',
                b'loc-v02-core\n':' p1_gnss=2 p1_meas=1 haptic=9 torch=3 torch_max_s=5',
                b'loc-v02-passive\n':' p1_gnss=2 p1_meas=1'}[selection]
            if (dest/'orbit-file.json').exists():
                import loc_xtra
                from store_root import U
                check(selection in (b'loc-v02-core\n',b'loc-v02-passive\n') and json.loads((dest/'orbit-file.json').read_bytes())==
                      loc_xtra.validate(U/'root-device'),'different predicted orbits')
                args+=' p1_xtra=1'
                if (selection==b'loc-v02-passive\n' and (U/'root-device/bin/p1-gnss').is_file()
                    and b'P1quit: deferred_gpu=1 phase=0' in (S/'build/artifacts/kernel.macho').read_bytes()):
                    args+=' p1_quit=2'
                if (dest/'gnss-m1').is_file():
                    check((dest/'gnss-m1').read_bytes()==b'query-first\n' and 'p1_quit=2' in args.split()
                          and b'P1loc: start_options=' in (S/'build/artifacts/kernel.macho').read_bytes(),
                          'missing START query or isolated stop profile')
                    args+=' p1_m1=1'
            gnss_inputs.profile(args.split())
        slpi_inputs.profile(args.split(),int(value))
    if (dest/'nfc-probe').is_file():
        import nfc_inputs
        value=(dest/'nfc-probe').read_bytes()
        check(value in (b'1\n',b'2\n',b'3\n',b'4\n') and (dest/'from-store.json').is_file() and
              small.name=='root-device.apfs' and cache and (dest/'rtc-boot').exists() and
              not any((dest/k).exists() for k in ('lab.map','kernel-from-store','use-var','camera-watch','audio-probe')),
              'unexpected NFC run')
        args+=' p1_nfc='+str(int(value))
        nfc_inputs.profile(args.split(),int(value))
    if (dest/'rtc-boot').exists():
        from rtc import calibrated
        args=re.sub(r'\bepoch=[0-9]+\b',calibrated(),args)
        check('epoch=' not in args and 'p1rtc=' in args,'clock mode')
    lab=dest/'lab.map' if (dest/'lab.map').is_file() else None
    if lab:
        info=json.loads((dest/'lab.json').read_text())
        args+=' p1_md=1 p1_gen='+str(info['generation'])
        if info.get('cut'):args+=' p1_cut='+str(info['cut'])
        if (dest/'lab-bus').exists():
            bus='p1_bus=2 p1_sectors='+str(info['sectors']) if info.get('shadow') else 'p1_bus=1'
            args=args.replace(' ufs=0 ',' ufs=2 ')+' '+bus+' var_hfs=ufs_darwin_data' 
        elif (dest/'use-var').exists():args+=' var_hfs=md2'
    if ipa==6:
        import ipa_qmi
        check((dest/'from-store.json').is_file() and cache and small.name=='root-device.apfs' and not lab,
              'QMI requires a verified installed System and RAM data')
        wan=(dest/'wan-rings').is_file()
        if wan:args+=' p1_wan=1'
        rf=0
        if (dest/'registration').exists():
            rf=int((dest/'registration').read_text())
            args+=' p1_rf='+str(rf)
        ipa_qmi.profile(args,wan,rf)
    if (dest/'from-store.json').exists():
        import store_dev
        store_dev.check_profile(dest,args)
    kernel=None
    if small.name=='root-metal.apfs':
        import metal_probe
        check((dest/'from-store.json').is_file() and cache and not lab and not seconds and
              not (dest/'kernel-from-store').exists() and 'raphael_metal=1' in args.split() and
              {'ufs=0','ufs_write=0','modem=0','adsp=0','wifi=0','gpu=1'}<=set(args.split()),
              'unexpected GPU test carrier')
        kernel=metal_probe.kernel()
    if (dest/'kernel-from-store').exists():
        import trial_kernel
        package=(dest/'kernel-from-store').read_text().strip()
        check((dest/'from-store.json').is_file() and not lab and cache and
              json.loads((dest/'from-store.json').read_bytes())['package']==package,'wrong installed kernel source')
        kernel=trial_kernel.selected(small.stem.removeprefix('root-'),package)
    payload=make_payload(dest/'ios.xnup',small,args,cache=cache,lab=lab,kernel=kernel)
    shots=(9,25,38,47,51,54,57,61,65,69,74,79) if profile=='perf' else (8,19,26,39,52,65)
    shots=() if camera==5 or record or small.name in ('root-radio.apfs','root-combined.apfs','root-device.apfs','root-field.apfs','root-store.apfs','root-audio.apfs','root-settings.apfs','root-camcycle.apfs','root-camgesture.apfs','root-camwatch.apfs','root-camfront.apfs') else shots+(85,94,105,118,132,148,165,184,207,230,255,280,310,340,380,440,500,560)
    plan=shots if seconds else ()
    if small.name=='root-settings.apfs':plan=(63,68,73,77,84,93,101,107,112,117,122,127,135,143)
    result,raw=run_payload(serial,payload,dest,seconds,6,plan)
    if record and result.startswith('returned'):
        try:
            path=dest/'library.rwrec'
            fb(serial,'oem','recording')
            fb(serial,'get_staged',path,timeout=110)
            with path.open('rb') as f:check(f.read(8)==b'RWREC003','unexpected recording')
            log('composition sequence',path.stat().st_size,'bytes')
        except RuntimeError as e:log('recording unavailable',e)
    ios_result(dest,seconds,result,raw)
def ios_result(dest,seconds,result,raw):
    all_logs=b'\n'.join(p.read_bytes() for p in sorted(dest.glob('live-*.log')))+b'\n'+raw
    milestones={s.decode():s in all_logs for s in (b'Hello from a dynamically linked program!',b'/sbin/launchd.ios',
        b'Successfully spawned backboardd[',b'Successfully spawned SpringBoard[',b'raphael-touch: GT9886 ready',
        b'System shell "com.apple.springboard" finished startup',b'gl_test: 1080 x 2340 drawn',b'panic(cpu',b'loader_return_after expired')}
    (dest/'results.json').write_text(json.dumps(dict(result=result,markers=milestones),indent=2)+'\n')
    log('markers',milestones)
    banner=b'loader_return_after expired' if seconds else b'the host asked for the end of the run'
    if (dest/'use-var').exists():banner=b'loader: persistent stop requests orderly XNU shutdown'
    check(result.startswith('returned') and b'panic(cpu' not in all_logs and b'Hello from a dynamically linked program!' in all_logs and banner in raw,'inspect iOS logs')
    log('PASS iOS dynamic user program and', 'scheduled' if seconds else 'manual', 'return')
    if (dest/'lab.json').exists():
        from lab_volume import collect
        g=json.loads((dest/'lab.json').read_text())['generation']
        real=int((dest/'use-var').exists())
        msg=f'K20/P1 data PASS var={real} previous={g} next={g+1} bytes=2097189 fsync=1 remount={1-real}'
        check(msg.encode() in all_logs and b'K20/P1 data failure' not in all_logs,'data test did not complete')
        if json.loads((dest/'lab.json').read_text()).get('shadow'):
            info=json.loads((dest/'lab.json').read_text())
            if info.get('inline'):
                check(not info.get('cut') and real and g==0 and (dest/'from-store.json').is_file(),
                      'invalid candidate volume')
                from store_candidate import collect
            elif info.get('cut'):from journal_trial import collect
            else:from shadow_volume import collect
            m=re.search(rb'P1 store: reads=(\d+) writes=(\d+) bytes=(\d+) flushes=(\d+) errors=(\d+) checked=(\d+) physical=(\d+)',raw)
            check(m and all(int(v)>0 for v in m.groups()[:4]) and m[5]==m[7]==b'0' and m[3]==m[6] and
                  b'P1 store: sparse RAM mailbox' in all_logs and b'P1 bus: private HFSX virtual block device' in all_logs and
                  b'init: /private/var on /dev/ufs_darwin_data' in all_logs and b'P1 lab: md2 mapped' not in all_logs,
                  'sparse readback, writes, flushes or isolation failed')
        elif (dest/'lab-bus').exists():
            m=re.search(rb'P1 bus: reads=(\d+) writes=(\d+) bytes=(\d+) flushes=(\d+) errors=(\d+) flash-writes=(\d+)',raw)
            check(m and all(int(x)>0 for x in m.groups()[:4]) and m.groups()[4:]==(b'0',b'0') and
                  b'P1 bus: private HFSX virtual block device' in all_logs and
                  b'init: /private/var on /dev/ufs_darwin_data' in all_logs and
                  b'P1 lab: md2 mapped' not in all_logs,'mailbox writes, flush or isolation not verified')
        collect('xnuloader',dest,raw)
def ufs_check(raw):
    for part in ('recovery','boot','dtbo'):
        with (PRE/(part+'.img')).open('rb') as f: sample=f.read(32*4096)
        marker=f'K20/P1 UFS {part} bytes={len(sample)} crc32={zlib.crc32(sample):08x}'
        check(len(sample)==131072 and marker.encode() in raw,'readback mismatch for '+part)
        log('UFS readback matches Android:',part,len(sample),'bytes')
    check(b'ufs_write=0' in raw and b'ufs_write=1' not in raw,'write configuration')
def smoke(serial,dest,seconds,cpus,storage=False):
    k=S/'build/artifacts/kernel.macho'; init=P/'out/qemu/init.apfs'
    check(k.read_bytes()[:4]==bytes.fromhex('cffaedfe') and init.read_bytes()[32:36]==b'NXSB','bad input')
    payload=dest/'smoke.xnup'
    # Match the Raphael profile, leave CPU0 available for UEFI live USB.
    args=f'loader_return_after={seconds} epoch={int(time.time())} gic_timer_irq=19 bootcpu=7 cpus={cpus} ufs={2 if storage else 0} ufs_write=0 modem=0 adsp=0 wifi=0 gpu=0 -v'
    subprocess.run([sys.executable,S/'xnuloader/mkpayload.py','-o',payload,'kernel='+str(k),'ramdisk='+str(init),'--cmdline',args],check=True,stdout=subprocess.DEVNULL)
    check(payload.stat().st_size<=0x3f00000 and unpack_xnup(payload.read_bytes())['kernel']==k.read_bytes(),'bad staged XNUP')
    result,raw=run_payload(serial,payload,dest,seconds)
    check(result.startswith('returned') and smoke_passed(raw),'RAM kernel did not pass all checks')
    if storage:ufs_check(raw)
    log('PASS native XNU, APFS, PID 1, fork/exec/wait and scheduled return')
def smoke_passed(raw):
    return (b'panic(cpu' not in raw and b'K20/P1 init pid=1 uid=0' in raw and
            b'K20/P1 kern.osrelease rc=0 value=22.5.0' in raw and
            b'K20/P1 APFS read=8 match=1' in raw and
            bool(re.search(rb'K20/P1 child=([1-9][0-9]*) wait=\1 exit=42\b',raw)) and
            b'loader_return_after expired' in raw)
def back():
    found=devices()
    if len(found)==1 and ((found[0]=='xnuloader' and var(found[0],'product',5)=='xnuloader') or
                         (from_phone(found[0]) and var(found[0],'product',5)=='raphael')):
        fb(found[0],'reboot',timeout=10);log('requested reboot to Android')
    deadline=time.monotonic()+150
    while time.monotonic()<deadline:
        if adb_up():
            if run(['adb','-d','shell','getprop','sys.boot_completed'],6)=='1':
                check(identity()==(PRE/'.target').read_text(),'different device after restart')
                log('Android boot completed, same phone, ADB root OK')
                return
        time.sleep(2)
    raise RuntimeError('Android recovery not observed within 150 s')
def finish_console(dest):
    (dest/'interactive').unlink(missing_ok=True)
    if (dest/'interactive-start').is_file() and not (dest/'interactive-returned').is_file():
        log('no automatic reboot on loss of monitor; use ram.py attach --run',dest.name)
        return
    if (dest/'from-store.json').is_file():
        import store_dev
        return store_dev.return_installed(dest)
    back()
def attach(dest):
    check(dest.resolve()==dest and (dest/'interactive-start').is_file() and not (dest/'interactive-returned').exists(),'missing interrupted run')
    payload=unpack_xnup((dest/'ios.xnup').read_bytes())
    epoch=re.search(rb'\b(?:epoch=\d+|p1rtc=\d+,\d+)\b',payload['cmdline'])
    check(epoch and b'loader_return_after=' not in payload['cmdline'],'not an interactive image')
    check(devices()==['xnuloader'] and var('xnuloader','product')=='xnuloader','loader not present')
    check(var('xnuloader','result').startswith('running'),'kernel not running')
    raw=fetch('xnuloader',dest/('attach-%d.log'%time.time()),True)
    check(epoch[0] in raw and payload['cmdline'].rstrip(b'\0') in raw and b'platform raphael' in (dest/'loader.log').read_bytes(),'loader session does not match')
    elapsed=max(0,time.time()-float((dest/'interactive-start').read_text()))
    try:
        result,raw=monitor_payload('xnuloader',dest,0,6,elapsed=elapsed)
        ios_result(dest,0,result,raw)
    finally:finish_console(dest)
def argument_parser():
    ap=argparse.ArgumentParser()
    ap.add_argument('action',choices=['probe','smoke','storage','ios','return','stop','attach','screen','buzz'])
    ap.add_argument('--run',help='exact interactive run ID for stop or a requested RAM trial screenshot')
    ap.add_argument('--guard-ui',action='store_true',help='cancel scripted preview actions after physical input')
    ap.add_argument('--interrupt-camera',action='store_true',help='explicitly shut down even if the camera is active')
    ap.add_argument('--local',action='store_true',help='use previously staged Android UFS file for the resident system')
    ap.add_argument('--installed-kernel',action='store_true',help='pin a temporary camera or UI run to the current slot kernel')
    ap.add_argument('--installed',metavar='PACKAGE',help='read the installed System slot in a temporary RAM-only session')
    ap.add_argument('--account-panel',action='store_true',help='open native Apple Account Settings in a non-tracing catalog run')
    ap.add_argument('--catalog',action='store_true',help='anonymous public store endpoints and a guarded product page on the temporary RAM volume')
    ap.add_argument('--radio-pages',action='store_true',help='open the Wi-Fi and Bluetooth Settings panes on a guarded RAM trial')
    loc=ap.add_mutually_exclusive_group()
    ap.add_argument('--orbits',action='store_true',help='supply the verified board XTRA file to the RAM GNSS service')
    ap.add_argument('--gnss-m1',action='store_true',help='query LOC START options and request continuous receiver operation only if supported')
    loc.add_argument('--gnss-passive',dest='gnss',action='store_const',const=8,
                     help='standalone GNSS with predicted orbits, no UI, playback or actuator tests')
    loc.add_argument('--gnss-core',dest='gnss',action='store_const',const=7,
                     help='standalone GNSS measurement statistics with native Core Haptics in RAM')
    loc.add_argument('--gnss-buzz',dest='gnss',action='store_const',const=6,
                     help='host-requested triplet with Raphael DT wf_0, exclusive RAM loader')
    loc.add_argument('--gnss-feel',dest='gnss',action='store_const',const=5,
                     help='manual single ERM replay one second after volume-up release, RAM only')
    loc.add_argument('--gnss-imu',dest='gnss',action='store_const',const=4,
                     help='standalone GNSS with delayed ERM and time-matched IMU control windows in RAM')
    loc.add_argument('--gnss-hardware',dest='gnss',action='store_const',const=3,
                     help='temporary standalone GNSS, bounded ERM test, request-only flashlight and live sensors')
    loc.add_argument('--gnss-standalone',dest='gnss',action='store_const',const=2,default=0,
                     help='GNSS-only fixes with real RTC, RAM sensor service and read-only haptics and flashlight ID')
    loc.add_argument('--gnss',dest='gnss',action='store_const',const=1,help='temporary low-power QMI LOC satellite session with the sensor service')
    ap.add_argument('--ram-join',action='store_true',help='allow a local one-shot association via wifi_join.py in RAM audio trials')
    ap.add_argument('--wifi-fw-power',action='store_true',help='use the firmware default instead of a zero PDEV limit in a temporary trial')
    ap.add_argument('--wifi-20',action='store_true',help='limit this temporary RAM Wi-Fi comparison to 20 MHz')
    nq=ap.add_mutually_exclusive_group()
    nq.add_argument('--slpi-service',dest='slpi_survey',action='store_const',const=10,default=0,help='live motion until graceful stop, paired with audio in RAM')
    nq.add_argument('--slpi-audio',dest='slpi_survey',action='store_const',const=9,default=0,help='independent SLPI and ADSP in RAM with Compass and low-level media fixture')
    nq.add_argument('--slpi-compass',dest='slpi_survey',action='store_const',const=8,default=0,help='20F66 Compass, calibrated rotation vectors and ambient light in RAM')
    nq.add_argument('--slpi-fusion',dest='slpi_survey',action='store_const',const=7,default=0,help='firmware rotation vectors, streaming light and magnetic heading in RAM')
    nq.add_argument('--slpi-motion',dest='slpi_survey',action='store_const',const=6,default=0,help='sensor HID and stock CoreMotion workload in RAM')
    nq.add_argument('--slpi-files',dest='slpi_survey',action='store_const',const=5,default=0,help='read-only factory registry, SDSP file service and SSC sampling in RAM')
    nq.add_argument('--slpi-rpc',dest='slpi_survey',action='store_const',const=4,default=0,help='sensor PD attach, listener request classification and SSC queries')
    nq.add_argument('--slpi-ssc',dest='slpi_survey',action='store_const',const=3,default=0,help='query sensor IDs and sample individually resolved motion sensors on SLPI')
    nq.add_argument('--slpi-link',dest='slpi_survey',action='store_const',const=2,default=0,help='signed sensor-DSP RAM boot and QRTR service discovery')
    nq.add_argument('--slpi-survey',dest='slpi_survey',action='store_const',const=1,default=0,help='sensor DSP firmware and SMEM directory, read-only RAM observation')
    nq.add_argument('--nfc-poll',action='store_const',const=4,dest='nfc',help='one NQ passive A/B/F discovery window and deactivation')
    nq.add_argument('--nfc-normal',action='store_const',const=3,dest='nfc',help='NQ normal power cycle and NCI core in RAM')
    nq.add_argument('--nfc-core',action='store_const',const=2,dest='nfc',help='normal mode NCI reset (keep) and init, temporary RAM only')
    nq.add_argument('--nfc-pins',action='store_const',const=1,dest='nfc',help='read the five verified Raphael NQ GPIOs in RAM')
    ap.add_argument('--rtc',action='store_true',help='boot using calibrated PM8150, no epoch argument')
    ap.add_argument('--lab',type=int,help='load generation N as a disposable 512 MiB HFSX md2')
    ap.add_argument('--capture-journal',action='store_true',help='snapshot only the virtual HFSX after a manual stop')
    ap.add_argument('--replay-journal',metavar='UTC',help='quarantined RAM journal test input')
    ap.add_argument('--shadow',action='store_true',help='simulate the full partition geometry in sparse RAM')
    ap.add_argument('--lab-bus',action='store_true',help='use the loader RAM mailbox for /private/var, no physical writes')
    ap.add_argument('--use-var',action='store_true',help='use the lab image as /private/var and shut down via XNU')
    ap.add_argument('--from-fastboot',action='store_true',help='resume this phone after macOS accessory approval')
    ap.add_argument('--floor',action='store_true',help='limit only the idle floor of the shared OSM domain')
    ap.add_argument('--adaptive',action='store_true',help='firmware OSM floor for CPU0, load-scaled CPU and GPU')
    ap.add_argument('--vbl',action='store_true',help='test QuartzCore with framebuffer refresh notifications')
    slim=ap.add_mutually_exclusive_group()
    slim.add_argument('--slim-select',action='store_const',const=1,dest='slim_select',help='select ADSP SLIMbus service in RAM')
    slim.add_argument('--slim-power',action='store_const',const=2,dest='slim_select',help='balanced ADSP SLIMbus power request')
    slim.add_argument('--slim-status',action='store_const',const=3,dest='slim_select',help='read powered NGD status, no controller writes')
    slim.add_argument('--tavil-service',action='store_const',const=10,dest='slim_select',
                      help='RAM-only iOS microphone device and guarded acoustic loop check')
    slim.add_argument('--tavil-capture',action='store_const',const=9,dest='slim_select',
                      help='isolated handset TX7/TX8 three-second capture statistics in RAM')
    slim.add_argument('--tavil-clocks',action='store_const',const=8,dest='slim_select',
                      help='isolated temporary WCD934x reset, capture defaults and master clock with rollback')
    slim.add_argument('--tavil-wake',action='store_const',const=7,dest='slim_select',
                      help='isolated codec wake, identification and rollback without capture')
    slim.add_argument('--tavil-supply',action='store_const',const=6,dest='slim_select',
                      help='observe two SPMI groups before read-only codec discovery')
    slim.add_argument('--tavil-id',action='store_const',const=5,dest='slim_select',
                      help='probe controller, query verified Tavil EAs, read page and ID without codec writes')
    slim.add_argument('--slim-capability',action='store_const',const=4,dest='slim_select',
                      help='one bounded NGD capability exchange, no codec or DMA')
    ap.add_argument('--adsp',type=int,choices=(0,1,2,7,9,11),default=0)
    ap.add_argument('--sound',type=int,choices=(0,1,2,4),default=0)
    ap.add_argument('--bt',type=int,choices=(0,1,6,8,9),default=0)
    ap.add_argument('--bt-compat',action='store_true',help='enable the HCI compatibility table')
    ap.add_argument('--fast-bt',action='store_true',help='test the supported 3 Mbaud physical UART')
    ap.add_argument('--registration-audit',action='store_true',help='check DMS, UIM, NAS, temperature and IPA with RF off')
    ap.add_argument('--registration-after',help='temporary NAS registration, same kernel as the given successful audit, no data session')
    ap.add_argument('--wan-rings',action='store_true',help='start the IPA WAN pair only after QMI completion, RF remains off')
    ap.add_argument('--ipa',type=int,choices=(0,2,3,4,5,6),default=0,help='IPA 2 audit, 3 votes, 4 PAS, 5 platform, 6 cold QMI only')
    ap.add_argument('--gsi-pairs',action='store_true',help='EE0 allocation and teardown of four pairs, no transfers')
    ap.add_argument('--gsi-tables',action='store_true',help='before MPSS, command/LAN, five table commands and SRAM readback, WAN off')
    ap.add_argument('--gsi-nop',action='store_true',help='EE0 command ring loopback before MPSS, no IPA data endpoints')
    ap.add_argument('--hall',type=int,choices=range(15),default=0,help='AKM09970 1=pins, 2=ID, 3=conversions, 4=stationary feedback, 5=isolated PWM, 6=one short low-speed pilot, 7=gated GPIO loopback, 8=stationary field tracking, 9=isolated loopback with relative field check, 10=short stroke with separate wake wait, 11=isolated Xiaomi waveform and clock transition check, 12=one supervised OEM cycle, 13=retract the interrupted 142 cycle, 14=one full return after a verified top observation')
    ap.add_argument('--from-top',action='store_true',help='DOWN only from the independently observed top in 166')
    ap.add_argument('--retract-only',action='store_true',help='DOWN only after the independent 143 observation')
    ap.add_argument('--front-cycle',action='store_true',help='one OEM raise, front capture and retraction in the witnessed RAM profile')
    ap.add_argument('--front-wake',action='store_true',help='enable one supervised low-speed stroke with the witnessed trial 139 reference')
    ap.add_argument('--front',type=int,choices=(0,1,2,3),default=0,help='retracted sensor off / ID / mode readback / frame, no lift')
    ap.add_argument('--hall-watch',action='store_true',help='observe the retracted AKM09970 field during a joint RAM test, no motor')
    ap.add_argument('--af',type=int,choices=(0,1,2,3),default=0,help='DW9763 off / identify / fixed / autofocus')
    ap.add_argument('--camera',type=int,choices=(0,1,4,5),default=0)
    ap.add_argument('--rear-warmup',type=int,choices=range(4,9),help='isolated preview only, complete DMA frames before first RAW')
    ap.add_argument('--scale',type=int,choices=(2,3),default=3)
    ap.add_argument('--record-library',action='store_true',help='record the scripted transition in RAM')
    ap.add_argument('--mode',choices=['DEBUG','RELEASE'],default='DEBUG')
    ap.add_argument('--seconds',type=int,choices=range(10,601),metavar='10..600',help='optional iOS test timeout (default off)')
    ap.add_argument('--profile',choices=['base','input','graphics','panel','perf'],default='base')
    ap.add_argument('--variant',choices=['gui','basic','cli','diag','metal','perf','camera','radio','combined','device','data','field','audio','settings','camcycle','camgesture','camwatch','camfront'],default='gui')
    ap.add_argument('--cpus',type=int,choices=[1,2,4,7],default=1,help='CPU0 stays with the live USB loader')
    return ap

def main():
    a=argument_parser().parse_args();os.umask(0o077)
    if a.variant=='metal':
        import metal_probe
        check(a.action=='ios' and a.local and a.installed and a.profile=='panel' and a.rtc and a.adaptive
              and a.cpus==7 and not any((a.installed_kernel,a.lab,a.use_var,a.seconds,a.ipa,a.gnss,
                  a.slpi_survey,a.camera,a.adsp,a.ram_join,a.record_library,a.bt,a.vbl)),'GPU RAM profile only')
        metal_probe.preflight()
    check(not a.wifi_fw_power or (a.ram_join and a.ipa==2 and a.installed and not a.installed_kernel and a.variant=='audio'),
          'automatic firmware power requires an explicit temporary wireless comparison')
    check(not a.wifi_20 or a.ram_join,'20 MHz comparison requires --ram-join')
    joint_front=(a.front==3 and a.hall in (3,10) and a.camera==5 and a.af==3 and a.slim_select==7 and
                 a.ram_join and a.profile=='panel' and a.sound==4)
    check(a.from_top==(a.hall==14),'select --from-top explicitly with --hall 14')
    check(a.retract_only==(a.hall==13),'select --retract-only explicitly with --hall 13')
    check(a.front_cycle==(a.hall==12),'select --front-cycle explicitly with --hall 12')
    check(a.front_wake==(a.hall==10) and (not a.front_wake or (joint_front and a.rtc and a.local and
          a.ipa==2 and not a.radio_pages and not a.hall_watch and not a.record_library and
          not a.wifi_fw_power and not a.wifi_20)),'explicit joint wake test required')
    check(not a.hall_watch or (joint_front and not a.radio_pages),'passive Hall observation needs joint RAM profile')
    joint_av=(a.variant=='camfront' and a.slim_select==10 and a.adsp==1 and a.sound==4 and
              a.camera==5 and a.af==3 and a.rear_warmup==4 and a.profile=='perf' and a.rtc and a.adaptive and
              not (a.ram_join or a.front or a.hall or a.bt or a.use_var or a.record_library or a.radio_pages))
    check(a.gnss!=8 or a.orbits,'passive GNSS needs orbits')
    if a.gnss_m1:
        import loc_reference
        check(a.gnss==8 and a.orbits,'M1 requires passive GNSS')
        loc_reference.verify_m1()
    check(not a.orbits or (a.gnss in (7,8) and a.variant=='device' and a.installed and a.rtc and not a.seconds),
          'orbits require an installed System with RAM data and the live GNSS profile')
    if a.gnss:
        import gnss_inputs
        check(a.slpi_survey==10 and a.action=='ios','GNSS needs the continuous RAM sensor service')
        gnss_inputs.verify(a.gnss)
    if a.slpi_survey:
        import slpi_inputs
        check(a.action=='ios' and a.variant=='device' and a.installed and a.local and a.ipa==2 and
              a.cpus==7 and a.rtc and a.adaptive and a.profile=='panel' and not
              (a.camera or a.front or a.hall or a.af or a.bt or a.adsp or a.sound or a.slim_select or a.ram_join or
              a.guard_ui or a.radio_pages or a.installed_kernel or a.seconds or a.lab or a.use_var or a.record_library or
              a.wifi_fw_power or a.wifi_20 or a.from_fastboot or a.nfc or a.hall_watch or a.catalog),
              'SLPI survey requires a temporary device workload')
        packed,_=slpi_inputs.verify()
        kernel=(S/'build/artifacts/kernel.macho').read_bytes()
        if a.slpi_survey>=6:
            import motion_inputs
            motion_inputs.references()
            check((b'P1decode: type=' in kernel)==(a.slpi_survey>=7),'motion kernel ABI mismatch')
            check((b'P1initial: type=' in kernel)==(a.slpi_survey>=8),'Compass kernel mismatch')
            if a.slpi_survey==10:
                check(b'P1service: streaming=' in kernel and b'P1service: ticks=' in kernel,'missing live sensor service')
            if a.slpi_survey>=9:
                import dual_dsp
                dual_dsp.inspect()
                check(all(k in kernel for k in (b'P1pair: attached=',b'P1pair: mapped=',b'P1pair: joined=',
                      b'P1pair: memory=',b'P1pair: restored=',b'raphael iOS media sink connected')),
                      'missing dual-edge support')
            check(all(k in kernel for k in (b'P1motion: tick=',b'P1quality: type=',b'P1cal: type=',b'p1_motion')),'missing motion ring')
        if a.slpi_survey>=5:
            import sensor_files
            sensor_files.references()
            check(all(k in kernel for k in (b'P1sreg: ready=',b'P1sfile: requests=',b'raphael-registry.bin')),'missing sensor read-only service')
        if a.slpi_survey>=4:
            import sensor_rpc_inputs
            sensor_rpc_inputs.verify()
            check(all(k in kernel for k in (b'P1sdma: stage=',b'P1frpc: open=',b'P1frpc: request=')),'missing isolated sensor RPC')
        if a.slpi_survey>=3:
            check(all(k in kernel for k in (b'P1ssc: peer=',b'P1suid: type=',b'P1ssc: stream=')),'missing SSC client')
        if a.slpi_survey>=2:
            check(all(k in kernel for k in (b'P1sensor: done=',b'P1island: on=',b'P1sensor: stage=')),'missing SLPI link support')
        check(all(v in kernel for v in (b'P1slpi: ready=',b'P1slpi: dir=',b'slpi-raphael.fw')),
              'missing SLPI probe')
    if a.nfc:
        import nfc_inputs
        check(a.action=='ios' and a.variant=='device' and a.installed and a.local and a.ipa==2 and
              a.cpus==7 and a.rtc and a.adaptive and a.profile=='panel' and not
              (a.camera or a.front or a.hall or a.af or a.bt or a.adsp or a.sound or a.slim_select or a.ram_join or
              a.guard_ui or a.radio_pages or a.installed_kernel or a.seconds or a.lab or a.use_var or a.record_library or
              a.wifi_fw_power or a.wifi_20 or a.from_fastboot),'NFC needs a temporary device workload')
        nfc_inputs.verify()
        kernel=(S/'build/artifacts/kernel.macho').read_bytes()
        check(b'P1nfc: pin=' in kernel,'missing NFC pin probe')
        if a.nfc in (2,3,4):
            check(b'P1nci: mode=' in kernel,'missing NFC core')
            nfc_inputs.core()
            if a.nfc>=3:
                check(b'P1nq: off=' in kernel,'missing normal NQ power sequence')
                nfc_inputs.normal()
            if a.nfc==4:
                check(b'P1nrf: map=' in kernel,'missing NQ poll')
                nfc_inputs.polling()
    if a.slim_select:
        check(a.action=='ios' and a.local and a.installed and (a.variant=='audio' or joint_av) and not a.seconds and
              a.ipa==2 and a.adsp==1 and a.sound in (0,4) and not a.installed_kernel and
              ((not a.front and not a.hall) or joint_front) and not a.lab and not a.guard_ui,
              'SLIMbus probe needs installed System and temporary data')
        import board_inputs
        board_inputs.gather()
        if a.slim_select>1:board_inputs.check_ngd()
        if a.slim_select>=4:
            import ngd_inputs
            from pack_ram import S as source_tree
            ngd_inputs.check_protocol()
            k=(source_tree/'build/artifacts/kernel.macho').read_bytes()
            check(b'P1cap: pre valid=' in k and b'P1cap: done code=' in k,'missing NGD implementation')
            if a.slim_select>=5:
                import tavil_bus
                tavil_bus.verify()
                check(b'P1tavil: done code=' in k and b'P1tavil: query part=' in k,'missing Tavil implementation')
            if a.slim_select>=6:
                import tavil_supply
                tavil_supply.verify()
                check(b'P1supply: rail=' in k and b'P1supply: vote valid=' in k,'missing supply observer')
            if a.slim_select>=7:
                import tavil_wake
                tavil_wake.verify()
                if a.slim_select==10:
                    import mic_service
                    mic_service.inputs()
                    if joint_av:
                        check(b'P1bob: owner=' in k and b'p1_av' in k,'shared camera supply absent')
                        mic_service.camera_tree(mic_service.C/'userland/root-camfront')
                    else:mic_service.tree_inputs(mic_service.C/'userland/root-audio')
                    check(a.sound==4 and all(v in k for v in (b'P1input: begin',b'P1input: close',b'P1input: device=',
                          b'P1input: finish',b'P1ngdirq: bits=')),'missing on-demand microphone implementation')
                if a.slim_select>=9:
                    import tavil_tx
                    tavil_tx.verify()
                    check(all(v in k for v in (b'P1amic: end',b'P1pcm: progress',b'P1pcm: end',b'P1amic: chan')),
                          'no handset microphone capture support')
                if a.slim_select>=8:
                    import tavil_capture
                    tavil_capture.verify()
                    check((joint_av or (not ((a.sound and a.slim_select!=10) or a.camera or a.af or a.front or a.hall or a.bt or a.ram_join or a.hall_watch or
                               a.record_library or a.radio_pages or a.use_var) and a.profile=='panel')) and a.rtc and a.adaptive and
                          all(x in k for x in (b'P1wcd: stop',b'P1wcd: bus',b'P1wcd: end',b'lnbclka2')),
                          'verified isolated WCD934x test required')
                shared=a.camera==5 and a.af==3 and b'P1share: window=' in k
                check(not a.hall_watch or b'P1rest: enabled groups=48 samples=8 motor=0' in k,
                      'missing passive Hall monitor')
                check((shared or (not a.camera and not a.af and not a.radio_pages)) and
                      b'P1reset: code=' in k and b'P1rail: stage=' in k,
                      'codec probe requires isolated or coordinated rear camera profile')
    check(not a.account_panel or a.catalog,'account panel requires guarded catalog')
    check(not a.catalog or (a.ram_join and a.profile=='panel' and a.camera==5 and a.af==3 and a.rtc and a.adaptive
          and not (a.radio_pages or a.guard_ui or a.nfc or a.hall or a.front or a.slim_select or a.hall_watch or a.lab or
          a.installed_kernel or a.vbl or a.use_var or a.from_fastboot or a.record_library)),'isolated temporary catalog profile')
    check(not a.radio_pages or (a.ram_join and a.camera==5 and a.profile=='panel' and not a.guard_ui),
          'guarded RAM Wi-Fi mode required')
    check(not a.ram_join or (a.action=='ios' and a.local and a.installed and a.variant=='audio' and not a.seconds
          and not a.record_library and not a.installed_kernel and (not a.hall or joint_front) and a.ipa==2 and a.adsp==1 and a.sound==4),
          'RAM Wi-Fi diagnostics require a local temporary audio trial')
    check(not a.installed or (a.action=='ios' and a.local and re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',a.installed)),
          'installed package requires a local development boot')
    if a.installed_kernel:
        import trial_kernel
        check(a.installed and a.variant in trial_kernel.VARIANTS,'installed kernel is restricted to installed camera and UI runs')
    check(not a.interrupt_camera or a.action=='stop','camera override is a stop option')
    if a.action in ('stop','screen','buzz'):
        check(a.run and re.fullmatch(r'\d{8}T\d{6}Z',a.run),'specify the exact run ID')
        d=PRIVATE/'runs'/a.run
        check(d.resolve()==d and (d/'interactive').is_file() and not (d/'results.json').exists(),'no active interactive session')
        os.kill(int((d/'interactive').read_text()),0)
        if a.action=='buzz':
            check(buzz_target(d),'active RAM ERM monitor required')
            (d/'request-buzz').touch(exist_ok=False)
            log('queued one manual haptic triplet for',a.run)
            return
        if a.action=='screen':
            check(user_screen_target(d),'manual screenshots require an active RAM audio, compass or front preview trial')
            (d/'request-screen').touch(exist_ok=False)
            log('queued one manual screenshot for',a.run)
            return
        if a.interrupt_camera:
            check((d/'installed-package').is_file() or (d/'from-store.json').is_file(),'camera guard not active for this boot')
            (d/'interrupt-camera').touch(exist_ok=False)
        (d/'request-stop').touch(exist_ok=a.interrupt_camera)
        log('queued stop for',a.run)
        return
    if a.seconds is None:a.seconds=0 if a.action=='ios' else 18
    lock=(PRIVATE/'ram.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    if a.action=='attach':
        check(a.run and re.fullmatch(r'\d{8}T\d{6}Z',a.run),'specify the exact run ID')
        return attach(PRIVATE/'runs'/a.run)
    if a.action=='return':
        found=devices();check(len(found)==1 and (found[0]=='xnuloader' or from_phone(found[0])),'target not active')
        return back()
    dest=PRIVATE/'runs'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    dest.mkdir(parents=True)
    log('run',dest.name,a.action,a.mode)
    check(not a.use_var or a.lab is not None,'md2 generation required')
    check(not (a.capture_journal or a.replay_journal) or (a.shadow and a.lab and a.lab>0 and
          not (a.capture_journal and a.replay_journal)),'journal experiment requires a single shadow mode')
    check(not a.shadow or (a.variant=='field' and a.lab_bus and a.rtc),'sparse field test with clock required')
    check(not a.lab_bus or (a.use_var and a.lab is not None),'HFSX mailbox requires --use-var and --lab N')
    if a.lab is not None or a.variant in ('data','field'):
        check(a.action=='ios' and a.local and a.lab is not None and not a.seconds and
              not a.from_fastboot and not a.record_library,'local interactive data test required')
        check((a.variant=='data' and not a.camera and not a.bt) or
              (a.variant=='field' and a.lab_bus and a.use_var and not a.front and a.profile=='panel'),
              'invalid data test or field configuration')
    if a.rtc:
        check(a.action=='ios' and a.local and not a.from_fastboot,'RTC test requires Android preflight')
        from rtc import calibrated,read
        token=calibrated()
        base,delta=map(int,token.split('=')[1].split(','))
        if not a.installed:
            now,lo,hi=read()
            check(base<=now and abs(now+delta-hi)<3,'RTC discontinuity')
        (dest/'rtc-boot').touch()
    if a.action=='ios':
        if a.hall:
            check(a.camera==5 and a.variant in ('device','audio') and not a.lab and
                  ((not a.front and not a.sound) or joint_front),'unverified hall pin inspection')
            import hall_inputs
            hall_inputs.config()
            if a.hall==10:
                import front_wake
                front_wake.verify(True)
                (dest/'front-wake').write_bytes(b'park-139\n')
            elif a.hall in (11,12,13,14):
                import oem_lift
                check(a.local and a.installed and a.variant=='device' and a.rtc and a.profile=='panel'
                      and not (a.adsp or a.front or a.ram_join or a.record_library or a.installed_kernel or a.seconds)
                      and a.ipa==2 and b'p1oem: stage=' in (S/'build/artifacts/kernel.macho').read_bytes(),
                      'unverified isolated OEM clock inspection')
                if a.hall==14:
                    import front_top
                    check(a.adaptive and not (a.af or a.bt or a.guard_ui or a.record_library or a.vbl) and
                          a.installed==front_top.PACKAGE,'isolated measured top return required')
                    front_top.inputs()
                    (dest/'from-top').write_bytes(b'166\n')
                elif a.hall==13:
                    import front_return
                    front_return.inputs()
                    (dest/'retract-only').write_bytes(b'143\n')
                elif a.hall==12:
                    oem_lift.full_inputs()
                    subprocess.run([sys.executable,Path(__file__).with_name('front-check.py')],check=True)
                    (dest/'front-cycle').write_bytes(b'xiaomi-141\n')
                else:oem_lift.verify(True)
            elif a.hall>=4:
                import lift_inputs
                check(a.installed and a.variant=='device' and not a.adsp,'isolated installed diagnostic required')
                lift_inputs.verify()
                if 5<=a.hall<=7 or a.hall==9:
                    lift_inputs.check_gate_inputs()
                if a.hall==6:
                    check(a.local and a.rtc and a.ipa==2 and a.profile=='panel' and not a.record_library,
                          'pilot requires isolated local diagnostic')
                    lift_inputs.check_pilot_inputs()
                if a.hall in (7,9):
                    lift_inputs.check_wave_inputs()
            (dest/'hall-probe').write_text(str(a.hall)+'\n')
            if a.hall_watch:(dest/'hall-watch').write_bytes(b'passive\n')
        if a.rear_warmup is not None:
            check(a.variant in ('camcycle','camgesture','camwatch','camfront'),'warmup is for rear preview diagnostics only')
            (dest/'rear-warmup').write_text(str(a.rear_warmup)+'\n')
        if a.variant in ('camcycle','camgesture','camwatch','camfront'):
            # perf adds only touch_lat=1 (scanout and input timestamps).
            # Camera profiles never schedule screenshots or frame recording.
            check(a.installed and a.local and a.camera==5 and a.af==3 and a.profile in ('panel','perf') and not a.front
                  and not a.seconds and a.ipa==2 and not a.record_library and not a.hall,'isolated rear preview test')
        if a.variant=='camwatch':
            check(a.profile=='perf' and a.rear_warmup==4,'passive rear profile requires scanout tracing and verified warmup')
        if a.variant=='settings':
            check(a.local and a.bt==9 and a.bt_compat and not a.camera and a.profile=='panel' and not a.seconds,'controlled settings UI trial')
        check(not a.wan_rings or a.ipa==6,'WAN rings need cold QMI')
        if a.registration_audit or a.registration_after is not None:
            check(a.wan_rings and a.ipa==6 and a.installed and
                  a.registration_audit==(a.registration_after is None),'one cold QMI registration mode only')
            import registration
            level=1 if a.registration_audit else 2
            registration.verify(level,a.registration_after)
            (dest/'registration').write_text(str(level)+'\n')
        if a.ipa==3:check(a.variant in ('settings','device') and not a.adsp,'IPA vote probe in isolated profile')
        if a.ipa>=4:
            import ipa_inputs
            check(a.local and a.variant=='device' and a.profile=='panel' and not (a.adsp or a.lab or a.hall or a.front),'isolated IPA firmware test')
            ipa_inputs.verify(a.ipa)
            if a.ipa==6:
                check(a.installed and a.rtc and a.adaptive and not a.camera and not a.record_library and
                      not a.af and not a.seconds and not (a.gsi_nop or a.gsi_pairs or a.gsi_tables),
                      'installed read-only System and isolated cold QMI diagnostic required')
                import ipa_qmi
                if a.wan_rings:
                    ipa_qmi.verify_wan()
                    (dest/'wan-rings').touch(exist_ok=False)
                else:ipa_qmi.verify()
        if a.gsi_nop or a.gsi_pairs or a.gsi_tables:
            check(a.ipa==5 and a.lab is None and not a.camera and not a.record_library and
                  sum((a.gsi_nop,a.gsi_pairs,a.gsi_tables))==1,'single isolated IPA 5 test required')
            ipa_inputs.verify_gsi()
            if a.gsi_tables:
                check(a.installed,'tables require verified installed System and RAM data')
                import ipa_tables
                ipa_tables.verify()
            elif a.gsi_pairs:
                check(a.installed,'isolated GSI allocation profile')
                ipa_inputs.verify_pairs()
            (dest/('gsi-tables' if a.gsi_tables else 'gsi-pairs' if a.gsi_pairs else 'gsi-nop')).touch()
        if a.floor or a.adaptive:
            check(not (a.floor and a.adaptive),'use one CPU policy')
            check(a.cpus==7 and a.profile in ('graphics','panel','perf'),'adaptive needs seven XNU CPUs and GPU')
            (dest/('loader-floor' if a.floor else 'adaptive-power')).touch()
        if a.adsp or a.sound or a.variant=='audio':
            check(a.local and (a.variant=='audio' or joint_av) and a.adsp and (not a.sound or a.adsp in (1,11)) and not a.lab and (not a.front or joint_front) and not a.record_library,'audio needs a verified device profile')
            from audio_inputs import plan as audio_plan
            audio_plan()
            if a.sound:
                import tfa_inputs
                tfa_inputs.verify()
            if a.slim_select:(dest/'slim-probe').write_text(str(a.slim_select)+'\n')
            (dest/'audio-probe').write_text(f'{a.adsp} {a.sound}\n')
        check(not a.bt_compat or a.bt==9,'HCI table requires --bt 9')
        check(not a.fast_bt or a.bt==9,'fast controller needs HCI')
        check(not a.ipa or a.variant in ('combined','radio','device','field','audio','settings','camcycle','camgesture','camwatch','camfront'),'IPA requires the MPSS radio profile')
        if a.front:
            check(a.camera==5,'front diagnostics require --camera 5')
            subprocess.run([sys.executable,Path(__file__).with_name('front-check.py')],check=True)
        check(not a.af or a.camera==5,'AF requires a rear session')
        check(not a.record_library or (a.variant=='perf' and a.profile=='perf' and a.camera!=5),'record only scripted library')
        check(a.camera!=5 or a.variant in ('camera','combined','device','field','audio','camcycle','camgesture','camwatch','camfront'),'rear camera data is not staged')
        from ios_images import verified
        images=(verified('system-radio' if a.local or a.variant in ('radio','combined','device','field','audio','settings','camcycle','camgesture','camwatch','camfront') else 'system'),verified('root-'+a.variant))
        if a.variant=='device':
            from store_root import U,matches_image
            tree=U/'root-device'
            import passive_loc
            check(passive_loc.selected(tree)==(a.gnss==8),'passive LOC jobs and boot profile differ')
            check(os.path.lexists(tree/'fw/p1-orbits.bin')==a.orbits,'orbit file and selected mode differ')
            if a.orbits:
                import loc_xtra
                from store_recovery import write_json
                write_json(dest/'orbit-file.json',loc_xtra.validate(tree))
                if a.gnss_m1:(dest/'gnss-m1').write_bytes(b'query-first\n')
            check(os.path.lexists(tree/'fw/slpi-raphael.fw')==bool(a.slpi_survey),'SLPI firmware and workload differ')
            check(os.path.lexists(tree/'fw/raphael-registry.bin')==(a.slpi_survey>=5),'registry image and workload differ')
            if a.variant=='device':
                import motion_inputs
                check(motion_inputs.selected(tree)==(a.slpi_survey>=6),'motion image and workload differ')
                if a.slpi_survey>=6:motion_inputs.validate(tree,a.slpi_survey)
            if a.slpi_survey:
                if a.slpi_survey>=5:
                    sensor_files.validate(tree,sensor_files.build()[0])
                slpi_inputs.validate(tree,packed,a.slpi_survey>=9)
                check(matches_image(tree,images[1]),'sensor image differs from its source tree')
                (dest/'slpi-survey').write_text(str(a.slpi_survey)+'\n')
                if a.gnss:(dest/'gnss').write_bytes({1:b'loc-v02-ram\n',2:b'loc-v02-standalone\n',3:b'loc-v02-joint\n',4:b'loc-v02-imu\n',5:b'loc-v02-feel\n',6:b'loc-v02-buzz\n',7:b'loc-v02-core\n',8:b'loc-v02-passive\n'}[a.gnss])
        if a.nfc:
            nfc_inputs.image(images[1],a.nfc)
            (dest/'nfc-probe').write_text(str(a.nfc)+'\n')
        if a.variant=='audio':
            import radio_pages
            from store_root import U,matches_image
            tree=U/'root-audio'
            radio_pages.verify(tree,a.radio_pages)
            import catalog
            catalog.verify(tree,a.catalog,a.account_panel)
            if a.account_panel:(dest/'account-panel').touch(exist_ok=False)
            if a.catalog:(dest/'catalog').touch(exist_ok=False)
            check(matches_image(tree,images[1]),'audio tree does not reproduce this image')
            if a.radio_pages:(dest/'radio-pages').touch(exist_ok=False)
        if a.guard_ui or a.variant=='camcycle':
            import camera_cycles
            from store_root import U,matches_image
            tree=U/'root-camcycle'
            check(a.variant=='camcycle' and (tree/'bin/guard-open').is_file()==a.guard_ui,'guarded preview flag mismatch')
            if a.guard_ui:
                check(a.installed and not a.installed_kernel and a.profile=='perf' and a.rear_warmup==4 and
                      (tree/'etc/rc.jobs').read_bytes()==camera_cycles.guarded_jobs() and matches_image(tree,images[1]),
                      'incorrect guarded preview')
                (dest/'guarded-cycle').touch(exist_ok=False)
        if a.variant=='camfront':
            import front_preview
            check(a.profile=='perf' and a.rear_warmup==4 and a.rtc and a.adaptive and not a.installed_kernel and
                  (joint_av or not (a.adsp or a.sound or a.ram_join or a.bt or a.guard_ui)),'front stream needs dedicated RAM image')
            front_preview.check_image(images[1])
            check((front_preview.TREE/'fw/adsp.mdt').is_file()==joint_av,'camera audio image mismatch')
            if joint_av:(dest/'camera-mic').write_bytes(b'rear-10\n')
            subprocess.run([sys.executable,Path(__file__).with_name('front-check.py')],check=True)
            (dest/'front-preview').write_bytes(b's5k3t2\n')
            (dest/'camera-watch').touch(exist_ok=False)
        if a.variant=='camwatch':
            from camera_watch import check_image
            check_image(images[1])
            (dest/'camera-watch').touch(exist_ok=False)
        if a.installed:
            import store_dev
            store_dev.prepare(a,dest,images[0])
            if a.ram_join:
                import wifi_join
                (dest/'ram-join').write_text(wifi_join.build()+'\n')
                if a.wifi_fw_power:(dest/'wifi-fw-power').write_text('auto\n')
                if a.wifi_20:(dest/'wifi-20').write_text('20\n')
            if a.installed_kernel:
                trial_kernel.selected(a.variant,a.installed)
                (dest/'kernel-from-store').write_text(a.installed+'\n')
            store_dev.enter(a.installed)
        elif a.local:
            from local_cache import map_image
            check(not a.from_fastboot,'fresh Android extent check required')
            if a.lab is not None:
                if a.capture_journal or a.replay_journal:
                    import journal_trial
                    journal_trial.prepare(dest,a.lab,a.replay_journal)
                else:
                    if a.shadow:from shadow_volume import prepare
                    else:from lab_volume import prepare
                    prepare(dest,a.lab)
                if a.use_var:(dest/'use-var').touch()
                if a.lab_bus:(dest/'lab-bus').touch()
            map_image(images[0],dest/'local.map')
    active=False
    try:
        serial=enter(a.mode,a.from_fastboot or bool(a.installed));active=True
        ready(serial,dest)
        if a.action in ('smoke','storage'):smoke(serial,dest,a.seconds,a.cpus,a.action=='storage')
        if a.action=='ios':ios(serial,dest,a.seconds,a.cpus,images,a.profile,a.vbl,a.bt,a.camera,a.scale,a.record_library,a.bt_compat,a.af,a.front,a.fast_bt,a.ipa)
    finally:
        if active:finish_console(dest)
if __name__=='__main__': main()
