#!/usr/bin/env python3
"""Assemble and re-open a native slot boot package. Offline, no phone writes.
The loader, command line, GPT binding, boot and recovery inputs stay private.
"""
import argparse,gzip,hashlib,json,os,re,shutil,struct,subprocess,sys,tempfile
from datetime import datetime,timezone
from pathlib import Path
from snapshot import ROOT,PRIVATE,check
from ios_images import verified,digest
from pack_ram import S,M,P,sha,u32,inputs,unpack_xnup,verify_boot,align
from store_slot import create_slot,validate_record,activation,mapping,crc_file
from store_layout import private,board_layout,STORE,BLK,MIB,DATA
from local_cache import bind_geometry
import ram,rtc
def location(run):
    check(re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',run),'invalid package id')
    p=STORE/run
    check(p.resolve()==p and p.is_dir() and p.stat().st_uid==os.getuid() and not p.stat().st_mode&0o077,'not private package')
    return p
def assemble_boot(out,mode,data):
    shim,fd,dtb,rd=inputs(mode)
    raw=shim+fd+data
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        k=Path(tmp)/'kernel.gz-dtb'
        k.write_bytes(gzip.compress(raw.ljust(align(len(raw),16),b'\0'),compresslevel=4,mtime=0)+dtb)
        subprocess.run([sys.executable,M/'Resources/Scripts/mkbootimg.py','--kernel',k,
            '--ramdisk',M/'Resources/ramdisk','--header_version','1','--board','HACKiOS','-o',out/'boot.img'],check=True)
    image=(out/'boot.img').read_bytes()
    verify_boot(image,shim,fd,dtb,data,rd)
    check(0<len(image)<=(ram.PRE/'boot.img').stat().st_size,'wrong boot size')
    with (out/'boot.padded').open('xb') as f:
        f.write(image);f.truncate((ram.PRE/'boot.img').stat().st_size);f.flush();os.fsync(f.fileno())
def loader(out,*,guarded_file=False):
    obj=out/'store.obj';target=out/'loader.efi'
    subprocess.run(['clang','--target=aarch64-unknown-windows','-ffreestanding','-fno-builtin','-fno-stack-protector','-fshort-wchar',
        '-mgeneral-regs-only','-O1','-Wall','-Wextra','-Wno-unused-parameter','-DP1_UEFI_STORE=1',*(['-DP1_GUARDED_FILE=1'] if guarded_file else []),'-I',out,
        '-c',S/'xnuloader/loader.c','-o',obj],check=True,cwd=out)
    subprocess.run(['lld-link','/subsystem:efi_application','/entry:efi_main','/nodefaultlib','/base:0xA1000000',
        '/timestamp:0','/out:loader.efi','store.obj'],check=True,cwd=out)
    obj.unlink()
    return target
def check_loader(out):
    b=(out/'loader.efi').read_bytes();pe=u32(b,0x3c)
    check(b[:2]==b'MZ' and b[pe:pe+6]==b'PE\0\0\x64\xaa' and
          struct.unpack_from('<H',b,pe+24)[0]==0x20b and struct.unpack_from('<H',b,pe+92)[0]==10,'store EFI type')
    check(b'P1 local: bound system slot' in b and b'P1 store: activation absent or invalid' in b and
          b'P1 RAM: XNUP' not in b and b'dedicated boot, maintenance only' in b and
          b'P1 store: sparse RAM mailbox' not in b,'store build isolation')
    for name,n in [('activation.bin',BLK),('slot.map',92)]:
        check((out/name).read_bytes()[:n] in b,'missing embedded binding '+name)
    return b
def camera_options(meta):
    # Generations 1-3 used the kernel default and have no camera option.
    # An explicit value must match the tested IMX586 rear-only profile.
    if 'sense' in meta:
        check(meta['sense'] is True and meta.get('motion') is True,'ambient and actuator require motion')
    if 'motion' in meta:
        check(meta['motion'] is True and meta.get('handset_av') is True,'store motion requires qualified AV')
    if 'handset_av' in meta:
        check(meta['handset_av'] is True and 'rear_warmup' in meta,'untested handset profile')
    if 'rear_warmup' not in meta:return {}
    n=meta['rear_warmup']
    check(type(n) is int and n==4,'untested store camera warmup')
    return dict(rear_warmup=n,**({'handset_av':True} if 'handset_av' in meta else {}),
                **({'motion':True} if 'motion' in meta else {}),**({'sense':True} if 'sense' in meta else {}))
def camera_request(rear_warmup,handset_av,motion=False,sense=False):
    check(type(sense) is bool,'invalid ambient and actuator selection')
    check(type(motion) is bool,'invalid motion service selection')
    check(type(handset_av) is bool,'invalid handset selection')
    return camera_options(dict(**({'rear_warmup':rear_warmup} if rear_warmup is not None else {}),
                               **({'handset_av':True} if handset_av else {}),**({'motion':True} if motion else {}),
                               **({'sense':True} if sense else {})))
def bootargs(root,*,rear_warmup=None,handset_av=False,motion=False,sense=False):
    args=ram.ios_args(0,7,root,'panel',False,9,5,3,False,True,3,0,True,2)
    # Trial 42 used this policy with the real TFA9874. Keep the -30 dB
    # attenuation, normal media only. root-store excludes the tone generator.
    args=ram.adaptive_args(args).replace(' adsp=0 ',' adsp=1 ')
    args+=' sound=4 sound_below=240 sound_gain=0'
    opts=camera_request(rear_warmup,handset_av,motion,sense)
    if opts:args+=' cam_warmup=4'
    if handset_av:
        # Leave space for the inline RAM carrier. The Wi-Fi driver's normal
        # quiet mode retains failures and avoids high-rate trace traffic.
        check(args.split().count('wifi_loud=1')==1,'unexpected wireless profile')
        # step_start() initializes wait_seconds to 10 before the optional override.
        check(args.split().count('wifi_wait=10')==1,'unexpected DSP wait policy')
        args=args.replace(' wifi_loud=1 ',' ').replace(' wifi_wait=10 ',' ')+' p1_slim=10 p1_av=2'
    if motion:args+=' p1_slpi=12' if sense else ' p1_slpi=11'
    args=re.sub(r'\bepoch=\d+\b',rtc.calibrated(),args)
    args+=' p1_md=0 p1_bus=3 p1_sectors=%d var_hfs=ufs_darwin_data'%board_layout().sectors
    fields=args.split()
    import bootline
    bootline.require(args)
    check(len({k.split('=')[0] for k in fields})==len(fields) and
          {'p1_rmtfs=1','ufs_write=0','ufs=2','chg=0','adsp=1','sound=4','sound_below=240','sound_gain=0',
           'cpufreq=3','power_policy=1','ipa_preboot=2','modem=0'}<=set(fields) and
          not any(v.startswith(('ufs_native','touch_exit','epoch=','loader_return','cam_front','p1_gen','rd=','secure=')) for v in fields),'unexpected boot args')
    return args
def verify(run,full=True):
    private();ram.backups_ok()
    out=location(run);meta=json.loads((out/'package.json').read_text())
    check(meta['source']==(ram.PRE/'.target').read_text() and meta['run']==run and meta['mode'] in ('DEBUG','RELEASE'),'package mismatch')
    expected={'boot.img','boot.padded','kernel.macho','loader.efi','root-store.apfs','system-radio.apfs','slot.map','activation.bin',
              'p1auto','p1-store-config.h','embedded.xnup','args.txt'}
    check(set(meta['files'])==expected,'incomplete package')
    for n,row in meta['files'].items():
        p=out/n
        check(p.is_file() and p.resolve()==p and p.stat().st_nlink==1 and p.stat().st_uid==os.getuid() and not p.stat().st_mode&0o077,'package file '+n)
        check(p.stat().st_size==row['bytes'] and (not full and n=='system-radio.apfs' or digest(p)==row['sha256']),'digest '+n)
    marker=(out/'activation.bin').read_bytes();table=(out/'slot.map').read_bytes()
    layout=board_layout()
    check(len(marker)==2*BLK and marker[:BLK]==marker[BLK:],'activation copies')
    rec=validate_record(marker[:BLK],layout,table)
    check(rec==meta['record'] and rec['system_length']==(out/'system-radio.apfs').stat().st_size and
          table==mapping(bind_geometry(),layout,rec['slot'],rec['system_length'],rec['crc32']),'slot binding')
    for kind,name in [('system','system-radio.apfs'),('root','root-store.apfs'),('kernel','kernel.macho')]:
        check(rec[kind+'_sha256']==meta['files'][name]['sha256'],'record hash '+kind)
    args=(out/'args.txt').read_text().strip()
    opts=camera_options(meta)
    check([x for x in args.split() if x.startswith('cam_warmup')]==
          (['cam_warmup=4'] if opts else []),'camera profile mismatch')
    check([x for x in args.split() if x.startswith(('p1_av','p1_slim'))]==
          (['p1_slim=10','p1_av=2'] if opts.get('handset_av') else []),'handset profile mismatch')
    check([x for x in args.split() if x.startswith('p1_slpi')]==
          (['p1_slpi=12'] if opts.get('sense') else ['p1_slpi=11'] if opts.get('motion') else []),'motion profile mismatch')
    if opts:check(args==bootargs(out/'root-store.apfs',**opts),'tested store profile changed')
    check('ufs_write=0' in args.split() and 'p1_bus=3' in args.split() and 'p1_md=0' in args.split() and
          'p1_sectors='+str(layout.sectors) in args.split() and 'p1rtc=' in args and 'epoch=' not in args and
          'loader_return' not in args and 'ufs_native' not in args and 'touch_exit' not in args,'bad persistent args')
    code=check_loader(out)
    if 'P1_PACKAGE_TOKEN' in (out/'p1-store-config.h').read_text():
        from store_slot import token
        check(b'getvar:p1-package' in code and token(marker,args).encode()+b'\0' in code,'package identity missing')
    data=(out/'embedded.xnup').read_bytes()
    want={'kernel':(out/'kernel.macho').read_bytes(),'loader.efi':code,'p1map':table,'ramdisk':(out/'root-store.apfs').read_bytes(),
          'usb':b'1\0','p1auto':b'1\0','cmdline':args.encode()+b'\0'}
    check(unpack_xnup(data)==want and len(data)<=0x3f00000,'XNUP differs')
    shim,fd,dtb,rd=inputs(meta['mode']);image=(out/'boot.img').read_bytes()
    verify_boot(image,shim,fd,dtb,data,rd)
    with (out/'boot.padded').open('rb') as b:
        check(b.read(len(image))==image and (out/'boot.padded').stat().st_size==(ram.PRE/'boot.img').stat().st_size,'boot padding')
        while chunk:=b.read(4*MIB):check(chunk==bytes(len(chunk)),'unexpected boot trailer')
    return out,meta
def tested_inputs(stamp,root,system,parent=None):
    """Pin an actual on-device UFS run even while the development kernel advances."""
    import local_cache
    check(re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',stamp or ''),'trial id')
    if (ROOT/f'evidence/p1/store-candidate-{stamp}.json').exists():
        import store_candidate
        check(parent is not None,'a RAM candidate requires an existing store')
        return store_candidate.tested(stamp,root,system,parent)
    record=json.loads((ROOT/f'evidence/p1/ufs-file-{stamp}.json').read_text())
    check(record['boot']==stamp and record['verified_gpt_luns']==6 and all(record[k] for k in (
        'loader_bound','system_verified','private_bus','mounted','springboard','graphics','touch','bt','clock',
        'en0','audio_apr','audio_sink','audio_cleanup','shutdown_dsp','clean','orderly','dual_guards',
        'mac_fsck','android_file_hash_match','boot_and_recovery_unchanged','android_returned')) and
        not any(record[k] for k in ('panic','data_error','audio_fault','automatic_tone')),'incomplete UFS proof')
    io=record['io']
    check(io['physical']==1 and io['errors']==0 and io['bytes']==io['checked']>0 and io['flushes']>0,
        'unverified UFS transfers')
    run=record['trial_file']
    check(re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',run),'unknown file')
    d=PRIVATE/'offline-file'/run/stamp
    check(d.resolve()==d and (d/'kernel').resolve()==d/'kernel' and digest(d/'boot.img')==record['boot_sha256'] and
          digest(d/'kernel')==record['kernel_sha256'] and digest(root)==record['root_sha256'],'trial files differ')
    components=unpack_xnup((d/'trial.xnup').read_bytes())
    args=bootargs(root).replace('p1_bus=3','p1_bus=4')
    args=re.sub(r'\bp1_sectors=\d+\b','p1_sectors=131072',args)
    layout=json.loads((d/'layout.json').read_text())
    expected=local_cache.descriptor(bind_geometry(),system.stat().st_size,crc_file(system),layout['system'])
    check(components['cmdline']==args.encode()+b'\0' and components['ramdisk']==root.read_bytes() and
          components['kernel']==(d/'kernel').read_bytes() and components['p1map']==expected,'trial payload or profile differs')
    return d/'kernel',{}
def clone_system(source,dst):
    """Create an independent copy-on-write file. A hard link would make a
    change to one generation visible in every other generation."""
    import ctypes
    check(source.is_file() and source.resolve()==source and not os.path.lexists(dst)
          and dst.parent.resolve()==dst.parent and source.stat().st_nlink==1 and
          source.stat().st_uid==os.getuid() and not source.stat().st_mode&0o077,'unsafe system clone')
    fn=ctypes.CDLL(None,use_errno=True).clonefile
    fn.argtypes=[ctypes.c_char_p,ctypes.c_char_p,ctypes.c_int]
    fn.restype=ctypes.c_int
    if fn(os.fsencode(source),os.fsencode(dst),0):
        code=ctypes.get_errno()
        raise OSError(code,os.strerror(code))
    check(dst.stat().st_nlink==1 and not dst.samefile(source) and dst.stat().st_size==source.stat().st_size,
          'system image clone did not isolate generations')

def build(parent=None,mode='DEBUG',trial=None):
    private();ram.backups_ok()
    system=verified('system-radio');root=verified('root-store');kernel=S/'build/artifacts/kernel.macho'
    opts={}
    if trial:kernel,opts=tested_inputs(trial,root,system,parent)
    from store_root import U
    from store_camera import DEFAULTS
    check(os.path.lexists(U/'root-store'/DEFAULTS)==bool(opts.get('handset_av')),
          'release camera volume requires its matching verified trial')
    import store_motion
    check(store_motion.selected(U/'root-store')==bool(opts.get('motion')),'release motion volume requires its verified trial')
    import store_sense
    check(store_sense.selected(U/'root-store')==bool(opts.get('sense')),'release light profile requires its verified trial')
    if opts.get('motion'):store_motion.verify_inputs(U/'root-store',kernel)
    slot,gen,uid=0,1,None
    if parent:
        _,prior=verify(parent)
        slot=1-prior['record']['slot'];gen=prior['record']['generation']+1;uid=bytes.fromhex(prior['record']['store_id'])
    run=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out=STORE/run;out.mkdir(mode=0o700)
    ram.log('private package',run,'slot',slot,'generation',gen)
    for src in (system,root,kernel):
        dst=out/('kernel.macho' if src==kernel else src.name)
        if src==system and parent and prior['record']['system_sha256']==digest(src):
            clone_system(location(parent)/src.name,dst)
        else:shutil.copyfile(src,dst)
        dst.chmod(0o600)
        check(digest(src)==digest(dst),'copy '+src.name)
    cmd=bootargs(root,**opts)
    rec=create_slot(out,out/system.name,out/root.name,out/'kernel.macho',cmd,slot,gen,uid)
    (out/'args.txt').write_text(cmd+'\n')
    loader(out);check_loader(out)
    (out/'p1auto').write_bytes(b'1\0')
    subprocess.run([sys.executable,S/'xnuloader/mkpayload.py','-o','embedded.xnup','loader.efi=loader.efi','p1auto=p1auto',
        'p1map=slot.map','kernel=kernel.macho','ramdisk=root-store.apfs','--cmdline',cmd,'--usb'],cwd=out,check=True,stdout=subprocess.DEVNULL)
    assemble_boot(out,mode,(out/'embedded.xnup').read_bytes())
    details={p.name:{'bytes':p.stat().st_size,'sha256':digest(p)} for p in out.iterdir()}
    meta=dict(run=run,parent=parent,mode=mode,trial=trial,source=(ram.PRE/'.target').read_text(),record=rec,files=details,**opts)
    with (out/'package.json').open('x') as f:json.dump(meta,f,indent=2);f.flush();os.fsync(f.fileno())
    verify(run)
    report=dict(package=run,slot=slot,generation=gen,parent=parent,trial=trial,activation_bytes=2*BLK,system_bytes=rec['system_length'],
                data_bytes=board_layout().data_length,boot_bytes=details['boot.img']['bytes'],kernel_sha256=rec['kernel_sha256'],
                system_sha256=rec['system_sha256'],root_sha256=rec['root_sha256'],native_boot_roundtrip=True,flash_tested=False,**opts)
    (ROOT/f'evidence/p1/store-build-{run}.json').write_text(json.dumps(report,indent=2)+'\n')
    ram.log('build, immutable inputs and Android v1 roundtrip PASS',run)
    return run
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('action',choices=['build','verify']);ap.add_argument('--run');ap.add_argument('--parent');ap.add_argument('--from-trial')
    a=ap.parse_args()
    if a.action=='build':build(a.parent,trial=a.from_trial)
    else:verify(a.run);ram.log('verified',a.run)
