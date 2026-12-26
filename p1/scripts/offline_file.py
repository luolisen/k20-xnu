"""A bounded UFS rehearsal, independent of the installation package.

Android creates a private disposable file and handles all F2FS changes. Recovery
then unmounts userdata, sets BLKROSET and obtains the final extent only through
a second read-only, no-recovery mount. Never trust a live Android FIEMAP for
writes. Pin both offline checkpoints and two full guard pairs in a one-use
loader. Nothing is installed into boot and no activation record is created.
"""
import argparse,fcntl,hashlib,json,os,re,secrets,shutil,struct,subprocess,sys,time,zlib
from datetime import datetime,timezone
from pathlib import Path
from snapshot import PRIVATE,ROOT,check
from pack_ram import S,P,unpack_xnup
import gpt,lab_volume as lab,ram,rescue,local_cache as cache,recovery_archive as arc
from store_layout import BLK,MIB
from store_slot import crc_file,c_bytes
from ios_images import digest,verified
import store_package
BASE=PRIVATE/'offline-file'
LENGTH=lab.SIZE+4*BLK
MEDIA=arc.TMP+'/media'
def stamp():return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
def directory(run,new=False):
    lab.ensure_private()
    check(re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',run),'invalid file trial id')
    BASE.mkdir(mode=0o700,exist_ok=True)
    d=BASE/run
    if new:d.mkdir(mode=0o700)
    for p in [BASE,d]:
        check(p.is_dir() and p.resolve()==p and not p.stat().st_mode&0o077 and p.stat().st_uid==os.getuid(),'unsafe private directory')
    return d
def new_file():
    ram.android_preflight();cache.setup()
    src=lab.verify(0);lab.fsck(src)
    d=directory(stamp(),True)
    data=d/'initial.bin'
    with data.open('xb') as f,src.open('rb') as a:
        f.write(b'K20FILE1'+secrets.token_bytes(2*BLK-8))
        shutil.copyfileobj(a,f,4*MIB)
        f.write(b'K20TAIL1'+secrets.token_bytes(2*BLK-8))
        f.flush();os.fsync(f.fileno())
    h=digest(data);remote=cache.REMOTE+'/'+h+'.p1test'
    check(data.stat().st_size==LENGTH and h==digest(data),'initial file')
    check(int(cache.shell('df -k /data | tail -1').split()[3])*1024>8<<30,'Android space')
    ram.log('creating a new, private Android file',d.name,'bytes',LENGTH)
    with data.open('rb') as f:
        cache.shell('umask 077; set -C; cat > '+remote+' && sync',timeout=300,stdin=f)
    check(cache.shell(f'test ! -L {remote} && stat -c %s:%u:%a:%h {remote}')==f'{LENGTH}:0:600:1' and
          cache.shell('sha256sum '+remote,timeout=100).split()[0]==h,'file staging')
    rec=dict(id=d.name,sha256=h,bytes=LENGTH,source=(ram.PRE/'.target').read_text(),seed=digest(src))
    (d/'source.json').write_text(json.dumps(rec,indent=2)+'\n')
    ram.log('staged Android file, double checksum PASS',d.name)
    return d.name
def source(run):
    d=directory(run)
    rec=json.loads((d/'source.json').read_text())
    h=rec['sha256']
    p=d/'initial.bin'
    check(p.resolve()==p and p.stat().st_size==LENGTH and rec['bytes']==LENGTH and rec['id']==run and
          rec['source']==(ram.PRE/'.target').read_text() and rec['seed']==digest(lab.verify(0)) and digest(p)==h,'file trial identity')
    with p.open('rb') as f:
        a=f.read(8192);f.seek(-8192,2);b=f.read(8192)
    check(a[:8]==b'K20FILE1' and b[:8]==b'K20TAIL1','wrong guards')
    return d,h,a,b
def get_blocks(start,count):
    check(start>=0 and 0<count<=512 and (start+count)*BLK<=arc.capacity(),'read bounds')
    body=rescue.query(f'dd if={arc.DATA} bs=4096 skip={start} count={count} 2>/dev/null')
    check(len(body)==count*BLK,'short UFS read')
    return body
def checkpoints(superblocks):
    fs,main=arc.geometry(superblocks,arc.capacity())
    sb=superblocks[1024:4096]
    shift=struct.unpack_from('<I',sb,20)[0]
    cp=struct.unpack_from('<I',sb,76)[0]
    check(shift==9 and 2<=cp and (cp+2*(1<<shift))*BLK<=main,'F2FS checkpoint region')
    rec=[]
    for start in (cp,cp+(1<<shift)):
        block=get_blocks(start,1)
        ver=struct.unpack_from('<Q',block)[0]
        flags,pack=struct.unpack_from('<II',block,132)
        check(1<pack<=1<<shift and get_blocks(start+pack-1,1)==block,'checkpoint pair')
        rec.append((ver,flags,start,block))
    newest=max(rec)
    check(newest[1]&1 and not newest[1]&(0x8|0x10|0x1000|0x4000) and rec[0][0]!=rec[1][0],'not a clean offline F2FS')
    return [(row[2],row[3]) for row in rec]
def check_file_map(text,size,main,system=False):
    rows=text.strip().splitlines();marker=rows.pop().split()
    check(marker==['OK',str(arc.capacity()),str(size),str(len(rows))],'offline map report')
    spans=[tuple(map(int,line.split())) for line in rows]
    cache.descriptor(cache.bind_geometry(),size,0,spans)
    check(all(first*BLK>=main and (first+count)*BLK<=arc.capacity()-(16<<20) for _,first,count in spans),'map overlaps filesystem metadata or end')
    if not system:check(len(spans)==1 and spans[0][0]==0 and spans[0][2]*BLK==LENGTH,'test file fragmented; no boot')
    return spans
def offline_map(out,h,sysimage):
    arc.guard()
    arc.push(P/'out/probes/offline-map','offline-map','700')
    superblocks=(out/'superblocks.bin').read_bytes()
    fs,main=arc.geometry(superblocks,arc.capacity())
    copies=checkpoints(superblocks)
    cmd=arc.linux('fsck.f2fs')+f' --dry-run --no-kernel-check -f {arc.DATA}'
    result=arc.shell(f'({cmd}) >{arc.TMP}/check.out 2>&1; echo $?',timeout=300)
    raw=rescue.query('cat '+arc.TMP+'/check.out');(out/'check.log').write_bytes(raw)
    check(result=='0' and raw.count(b'[Ok..]')>=8 and b'SIT valid block bitmap checking' in raw and
        not re.search(rb'\[(Fail|FIX|ASSERT|ERROR)',raw,re.I),'F2FS check failed')
    arc.guard();arc.shell('mkdir -m 700 '+MEDIA)
    arc.shell(f'mount -t f2fs -o ro,norecovery,nosuid,nodev,noexec {arc.DATA} {MEDIA}')
    try:
        m,=[row.split() for row in arc.shell('cat /proc/mounts').splitlines() if row.split()[1]==MEDIA]
        check(m[2]=='f2fs' and m[3].split(',')[0]=='ro' and arc.shell('blockdev --getro '+arc.DATA)=='1','must be read-only')
        om=arc.TMP+'/offline-map '
        text=arc.shell(om+h+' offline-file',180)
        check(arc.shell(om+h+' offline-file',180)==text,'file extent changed')
        (out/'file.extents').write_text(text+'\n')
        target=check_file_map(text,LENGTH,main)
        sh=digest(sysimage)
        rows=arc.shell(om+sh+' offline-system',300)
        (out/'system.extents').write_text(rows+'\n')
        system=check_file_map(rows,sysimage.stat().st_size,main,True)
        check(arc.shell(f'sha256sum {MEDIA}/local/k20-xnu-p1/{sh}.apfs',300).split()[0]==sh,'wrong APFS')
        file_hash=arc.shell(f'sha256sum {MEDIA}/local/k20-xnu-p1/{h}.p1test',120).split()[0]
        first=target[0][1];end=first+LENGTH//BLK
        check(all(b+n<=first or b>=end for _,b,n in system) and end*BLK<=fs,'overlap')
    finally:arc.shell('umount '+MEDIA,60)
    arc.guard()
    check(checkpoints(superblocks)==copies and get_blocks(0,2)==superblocks,'checkpoint changed during offline audit')
    check(arc.shell(f'dd if={arc.DATA} bs=4096 skip={first} count={LENGTH//BLK} 2>/dev/null | sha256sum',180).split()[0]==file_hash,
          'physical and file bytes differ after unmount')
    ram.log('offline F2FS clean, both checkpoints stable, one guarded extent, system extents',len(system))
    return first,system,copies,main//BLK,file_hash

def recovery_walk(run,expected,action=None):
    d,h,a,b=source(run)
    out=d/stamp();out.mkdir(mode=0o700)
    sysimage=verified('system-radio')
    rescue.android_guard()
    check(len(gpt.capture())==6,'GPT')
    image,_=rescue.ramdisk()
    stock=ram.stock_for_boot()
    check('OKAY' in ram.fb(stock,'boot',image,timeout=70),'temporary recovery rejected')
    time.sleep(2);rescue.wait_recovery()
    check(ram.from_phone(ram.run(['adb','-d','get-serialno'],5)) and sum(rescue.check_gpt())==100,'unknown recovery target')
    do_return=True
    try:
        arc.prep(out)
        first,system,copies,main,actual=offline_map(out,h,sysimage)
        check(actual==expected and get_blocks(first,2)==a and get_blocks(first+2+lab.SIZE//BLK,2)==b,'wrong private file or guard')
        info=dict(first=first,system=system,copies=[(addr,blk.hex()) for addr,blk in copies],main=main,actual=actual)
        (out/'layout.json').write_text(json.dumps(info,indent=2)+'\n')
        ram.log('offline map plus byte-for-byte guards PASS',out.name)
        if action:
            boot=action(d,out,info)
            arc.guard()
            check(checkpoints((out/'superblocks.bin').read_bytes())==copies and sum(rescue.check_gpt())==100,'binding shifted')
            check(get_blocks(first,2)==a and get_blocks(first+2+lab.SIZE//BLK,2)==b,'guard changed')
            check(boot==out/'boot.img' and not boot.is_symlink() and digest(boot)==(out/'boot.sha256').read_text().strip(),'trial boot changed')
            do_return=False
            ram.run(['adb','-d','reboot','bootloader'],12)
            serial=ram.wait_type('raphael',110)
            check(ram.from_phone(serial),'different bootloader')
            check('OKAY' in ram.fb(serial,'boot',boot,timeout=80),'RAM trial not accepted')
            ram.log('one-shot test boot accepted',out.name)
        return out
    finally:
        if do_return:
            check(ram.from_phone(ram.run(['adb','-d','get-serialno'],5)) and rescue.sh('getprop ro.twrp.version'),'wrong recovery')
            ram.run(['adb','-d','reboot'],12)
            time.sleep(3);ram.back()
            check(len(gpt.capture())==6,'return GPT')

def private_volume(run,count):
    check(type(count)==int and 0<=count<10000 and re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',run),'invalid trial count')
    if count==0:return lab.verify(0)
    p=lab.LAB/f'ufs-{run}-{count:04d}.img'
    lab.validate_file(p)
    rec=json.loads(p.with_suffix('.json').read_text())
    check(rec['file']==run and rec['boot']==count and rec['sha256']==digest(p) and rec['fsck'],'changed file checkpoint')
    return p

def compile_trial(d,out,info,volume):
    _,h,a,b=source(d.name)
    sysimage=verified('system-radio')
    m=cache.descriptor(cache.bind_geometry(),sysimage.stat().st_size,crc_file(sysimage),info['system'])
    cp0,cp1=info['copies']
    check(cp0[0]+512==cp1[0] and cp1[0]<info['main'] and info['main']<=info['first'] and
          info['first']+LENGTH//BLK<=arc.capacity()//BLK-4096,'binding bounds')
    root=verified('root-store');kernel=S/'build/artifacts/kernel.macho'
    cmd=store_package.bootargs(root).replace('p1_bus=3','p1_bus=4')
    cmd=re.sub(r'\bp1_sectors=\d+\b','p1_sectors=131072',cmd)
    check('p1_bus=4' in cmd.split() and 'p1_md=0' in cmd.split() and 'p1_sectors=131072' in cmd.split() and len(cmd)<525,'wrong trial args')
    header='/* Ephemeral recovery snapshot, one offline test only. */\n'
    for name,blob in [('p1_expected_map',m),('p1_expected_args',cmd.encode()+b'\0'),('p1_file_head',a),('p1_file_tail',b),
                      ('p1_cp_a',bytes.fromhex(cp0[1])),('p1_cp_b',bytes.fromhex(cp1[1]))]:
        header+=c_bytes(name,blob)
    for name,v in [('p1_file_first',info['first']),('p1_file_capacity',arc.capacity()//BLK),('p1_main_start',info['main']),
                   ('p1_cp_first',cp0[0]),('p1_file_crc',crc_file(volume))]:
        check(type(v)==int and 0<v<1<<32,'binding constant');header+=f'#define {name} {v}ULL\n'
    (out/'p1-store-config.h').write_text(header)
    loader=store_package.loader(out,guarded_file=True)
    binary=loader.read_bytes()
    check(b'P1 file: one-use offline test' in binary and b'P1 file: both checkpoints' in binary and
          b'P1 local: bound system slot' not in binary and b'P1 RAM: XNUP' not in binary and
          b'dedicated boot, maintenance only' in binary and all(raw in binary for raw in (a,b,m,bytes.fromhex(cp0[1]),bytes.fromhex(cp1[1]))),'loader variant')
    want={'p1map':m,'p1auto':b'1\0','kernel':kernel.read_bytes(),'ramdisk':root.read_bytes(),'loader.efi':binary}
    for key,value in want.items():
        if key!='loader.efi':(out/key).write_bytes(value)
    subprocess.run([sys.executable,S/'xnuloader/mkpayload.py','-o','trial.xnup',*[k+'='+k for k in want],'--cmdline',cmd,'--usb'],
                   cwd=out,check=True,stdout=subprocess.DEVNULL)
    raw=(out/'trial.xnup').read_bytes()
    check(unpack_xnup(raw)==dict(want,usb=b'1\0',cmdline=cmd.encode()+b'\0'),'trial roundtrip')
    store_package.assemble_boot(out,'DEBUG',raw)
    (out/'boot.padded').unlink()
    (out/'boot.sha256').write_text(digest(out/'boot.img')+'\n')
    ram.log('single-use UEFI, XNU, root and local maps roundtrip PASS')
    return out/'boot.img'

def composite_sha(a,p,b):
    h=hashlib.sha256(a)
    with p.open('rb') as f:
        while data:=f.read(4*MIB):h.update(data)
    h.update(b)
    return h.hexdigest()
def collect_volume(run,count,out):
    d,h,a,b=source(run)
    remote=cache.REMOTE+'/'+h+'.p1test'
    check(cache.shell(f'test ! -L {remote} && stat -c %s:%u:%a:%h {remote}')==f'{LENGTH}:0:600:1','file metadata')
    check(cache.shell('readlink -f '+remote)==remote,'file path')
    sig=cache.shell('sha256sum '+remote,timeout=120).split()[0]
    fsout=lab.LAB/f'ufs-{run}-{count:04d}.img'
    tmp=lab.LAB/(out.name+'.return')
    check(not fsout.exists() and not tmp.exists(),'readback file exists')
    child=subprocess.Popen(['adb','-d','exec-out','su','-c','cat '+remote],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        with tmp.open('xb') as f:
            check(child.stdout.read(8192)==a,'leading guards changed')
            n=lab.SIZE
            while n:
                v=child.stdout.read(min(n,4*MIB));check(v,'short volume')
                f.write(v);n-=len(v)
            f.flush();os.fsync(f.fileno())
        check(child.stdout.read(8192)==b and not child.stdout.read(1) and child.wait(timeout=30)==0 and
              not child.stderr.read(),'tail guard or transport failure')
    finally:
        if child.poll() is None:child.kill();child.wait()
    check(composite_sha(a,tmp,b)==sig and sig!=h,'readback mismatch or unchanged')
    lab.fsck(tmp)
    tmp.rename(fsout);tmp.with_suffix('.fsck').rename(fsout.with_suffix('.fsck'))
    rec=dict(file=run,boot=count,fsck=True,sha256=digest(fsout),composite=sig,live=out.name)
    with fsout.with_suffix('.json').open('x') as f:json.dump(rec,f,indent=2);f.flush();os.fsync(f.fileno())
    check(private_volume(run,count)==fsout,'promoted volume')
    ram.log('Android file guards, full SHA-256, both HFSX headers and fsck PASS',count)
    return fsout

def live_info(out):
    logs=b'\n'.join(p.read_bytes() for p in sorted(out.glob('*.log')) if p.name!='check.log')
    data=re.search(rb'K20/P1 store PASS prior=(\d+) boot=(\d+) bytes=(\d+) fsync=1',logs)
    io=re.search(rb'P1 store: reads=(\d+) writes=(\d+) bytes=(\d+) flushes=(\d+) errors=(\d+) checked=(\d+) physical=(\d+)',logs)
    facts=dict(boot=out.name,loader_bound=b'P1 file: both checkpoints, both guards and 512 MiB verified' in logs,
               system_verified=b'P1 UFS: system verified' in logs,private_bus=b'P1 bus: private HFSX virtual block device' in logs,
               mounted=b'init: /private/var on /dev/ufs_darwin_data' in logs,springboard=b'System shell "com.apple.springboard" finished startup' in logs,
               graphics=bool(re.search(rb'OpenGL ES 3 context for CoreAnimation[^\n]*; FD640;',logs)),
               touch=b'raphael-touch: GT9886 ready' in logs,bt=b'PowerState:1 managerState:5' in logs,clock=b'P1 clock: PM8150 calibrated' in logs,
               en0=bool(re.search(rb'K20/P1 radio tick=\d+ bt=-?\d+ en0=[1-9]\d* up=1 running=1',logs)),
               sim_ready=b'K20/P1 cell sim=4 slot=2' in logs,
               charge_observed=b'p1charge: valid=1 ' in logs,
               adaptive_cpu=b'cpufreq: OSM group ' in logs,
               audio_apr=b'adsp: THE AUDIO DSP IS UP AND LINKED' in logs,
               audio_sink=b'sound: raphael iOS media sink connected' in logs,
               audio_fault=any(k in logs for k in (b'tfa9874: stopping:',b'tfa9874: preparation failed',
                   b'amplifier start failed',b'sound: STOPPED SHORT')),
               audio_cleanup=b"sound: everything of the sound's is stopped and put back" in logs,
               automatic_tone=b'K20/P1 playback ' in logs,
               host_power_ack=b'P1 power: host=1 ack=1 action=0' in logs and
                   b'P1 power: orderly request source=host halt=1' in logs,
               shutdown_dsp=bool(re.search(rb'adsp: the audio DSP is off:[^\n]*and TrustZone has shut it down',logs)),
               pmic_temperatures=sorted({int(t) for t in re.findall(rb'p1charge: valid=1 [^\n]*? T=(-?\d+)',logs)}),
               panic=b'panic(cpu' in logs,data_error=b'K20/P1 data failure' in logs,orderly=b'loader: persistent stop requests orderly XNU shutdown' in logs,
               clean=b'P1 store: clean shutdown and activation readback=1' in logs,
               data=list(map(int,data.groups())) if data else [],
               io=dict(zip('reads writes bytes flushes errors checked physical'.split(),map(int,io.groups()))) if io else {})
    return facts

def monitor(out):
    serial=ram.wait_type('xnuloader',155)
    check(serial=='xnuloader','different loader')
    status=ram.var(serial,'result',90)
    ram.log('local loader',status[:70])
    if not status.startswith('running'):
        ram.fetch(serial,out/'binding.log',not status.startswith('returned'))
        (out/'result.txt').write_text(status+'\n')
        check(status.startswith('not-started') or status.startswith('returned'),'unexpected state, inspect first')
        ram.back()
        check(len(gpt.capture())==6,'early return GPT')
        raise RuntimeError('offline test returned early; inspect private log')
    run=PRIVATE/'runs'/out.name
    run.mkdir(mode=0o700)
    (run/'interactive-start').write_text(str(time.time())+'\n')
    (run/'use-var').touch();(run/'guarded-file').touch()
    (run/'file-session').write_text(str(out)+'\n')
    ram.fetch(serial,run/'loader.log',True)
    status,raw=ram.monitor_payload(serial,run,0,6)
    (out/'result.txt').write_text(status+'\n')
    check(status.startswith('returned'),'kernel still running or rebooted')
    (run/'interactive').unlink(missing_ok=True)
    info=live_info(run)
    ram.log('UFS result',info)
    ram.back()
    return info

def report(run,count,out,info):
    check(ram.from_phone(ram.run(['adb','-d','get-serialno'],5)) and len(gpt.capture())==6,'bad return target')
    for n in ('boot','recovery'):
        check(cache.shell('sha256sum /dev/block/by-name/'+n).split()[0]==digest(ram.PRE/(n+'.img')),'changed '+n)
    rec=dict(**info,trial_file=run,android_returned=True,boot_and_recovery_unchanged=True,verified_gpt_luns=6)
    rec.update(kernel_sha256=digest(out/'kernel'),root_sha256=digest(out/'ramdisk'),boot_sha256=digest(out/'boot.img'))
    path=ROOT/f'evidence/p1/ufs-file-{out.name}.json'
    path.write_text(json.dumps(rec,indent=2)+'\n')
    io=rec['io']
    check(rec['loader_bound'] and rec['system_verified'] and rec['private_bus'] and rec['mounted'] and not rec['panic'] and not rec['data_error']
        and rec['orderly'] and rec['clean'] and rec['data']==[count,count+1,2097189] and io and io['physical']==1 and
        not io['errors'] and min(io['reads'],io['writes'],io['flushes'],io['bytes'])>0 and io['checked']==io['bytes'],'store did not complete cleanly')
    collect_volume(run,count+1,out)
    rec.update(dual_guards=True,android_file_hash_match=True,mac_fsck=True)
    path.write_text(json.dumps(rec,indent=2)+'\n')
    check(rec['springboard'] and rec['graphics'],'UI milestones missing')
    ram.log('physical HFSX file trial completed',count+1)
def trial(run,count):
    d,h,a,b=source(run);p=private_volume(run,count)
    lab.fsck(p)
    expected=composite_sha(a,p,b)
    check(count or h==expected,'seed changed')
    out=recovery_walk(run,expected,lambda root,dest,info:compile_trial(root,dest,info,p))
    time.sleep(1)
    rec=monitor(out)
    report(run,count,out,rec)
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('action',choices=['create','audit','boot'])
    ap.add_argument('--file');ap.add_argument('--previous',type=int,default=0)
    a=ap.parse_args()
    lock=(PRIVATE/'ram.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    if a.action=='create':new_file()
    elif a.action=='audit':
        d,h,head,tail=source(a.file)
        recovery_walk(a.file,composite_sha(head,private_volume(a.file,a.previous),tail))
    else:trial(a.file,a.previous)
