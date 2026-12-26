"""Authenticated local inputs for the isolated Raphael motion image."""
import argparse,hashlib,json,os,plistlib,shutil,stat,subprocess,tempfile
from pathlib import Path
from snapshot import ROOT,PRIVATE,check
from ios_images import digest
from store_recovery import write_json
from store_root import U
import slpi_inputs as slpi
import ids_bundle as ids
from pack_ram import P
CACHE=P/'private/apple-services/20F66-motion'
PROGRAM=Path('usr/libexec/locationd')
PLIST=Path('System/Library/LaunchDaemons/com.apple.locationd.plist')
BIN=Path('sbin/locationd')
JOB=Path('LaunchDaemons')/PLIST.name
PROBE=Path('bin/p1-motion')
HID=Path('lib/libhakios.dylib')
COMPASS=Path('lib/libp1.compass.dylib')
TARGET=Path('Applications/Compass.app')
INJECT=Path('etc/inject.conf')
PAIR=b'/redwood/lib/libp1.compass.dylib Compass\n'
PROBES=P/'out/probes/motion'
SOURCE=ROOT/'p1/src'
BINARY_SHA='3348ec8edc8e73d183ef19b33a1fd9b1338a988af2f45b9fa189ccca3f9016c6'
JOB_SHA='4ce8e8daf9bca20305c5e0c9ba891bfcae39a8c36600c22565bbbb3e61152e50'
PROTO={
    'cal':'32a322d034c6e2716953905c3367d61d3bad2227100771b278853eb20017fd7a',
    'gyro_cal':'34af73f8a0d6f2b017b43c1e681121a0b7bb75a1dd243abef720a89bdcb4d8d9',
    'mag_cal':'a8042b219fb46132165f12b4b6a9b34e134bc6b59e30cca0589eb791ebed87f5',
    'gyro':'dfacf386ec7729eaf6a8d8fb6910f4f14780deaf462b78fb90b1c68745361a52',
    'mag':'a5e2d6c505d2166bf2a6e700ae0b9531c45bfe4d9446f6a983a9be73adb00ca1',
    'accel':'bcf06c3d17711f6539a1fbb099fd8b49f40f052f38d5554202c8cb73202f1fd2',
    'ambient_light':'1f44ba28ac28351c9eee29c0f8c31d2415e40ff99749499ca2eb8f110eef17c8',
    'proximity':'5df9d3491c4f99f76a7b4d69d06f3678aec9363678c1f5213c6de6cf496b83f3',
    'geomag_rv':'63d7480cdacfcdd7d8a8269e2d83eebcedab7c6d2eb8fb61535e5be92c433bd6',
    'game_rv':'b5bb7e46dad4b84c16062eb162946a09ed35f36b3271f29afec4d5b2f3a0a889',
    'device_orient':'fce990195928c74c0864e66f4f0c1a5cdffa45b60d26be27f718015abc462783',
    'std_sensor':'2eb50491f8f517da368cde22f5098023f139bd4b626ed387b20b20282417287e'}
REFS={'userland/userland/src/inject.c':'17a62bcf0a157f850bb1e44fbfb6db35785ef50de86205a0172727e343a58071',
      'userland/userland/src/sensors_probe.m':'9b279bbd109ae41d44ce81232ba9be07e7ebd16e778fc954f5ff8197356d2193',
      'include/board/motion.h':'97174b94731a61c4f8a67aba2eed4a14f437e4cee3dfa8e183f0c2cdeaecbf2b',
      slpi.VPATH+'vayu_ssc.c':'0a2c6900f9c2cc08bcfcfd11fda88ade8bbe252ef26e7d94742bb403c9891ac5'}
def references():
    slpi.board.verified()
    for name,sha in PROTO.items():
        f=slpi.board.INPUT/'vendor/etc/sensors/proto'/('sns_'+name+'.proto')
        check(f.resolve()==f and digest(f)==sha,'unexpected sensor protocol '+name)
    for name,sha in REFS.items():
        b=subprocess.check_output(['git','--git-dir='+str(slpi.REF),'show',slpi.VAYU+':'+name])
        check(hashlib.sha256(b).hexdigest()==sha,'different Vayu reference '+name)
    reg=PRIVATE/'pre-p1/persist.img'
    before=json.loads((reg.parent/'snapshot.json').read_bytes())['files'][reg.name]['sha256']
    check(reg.resolve()==reg and digest(reg)==before,'persist backup changed')
    sensors=set(subprocess.check_output(['7z','x','-so','-spd',reg,'sensors/sensors_list.txt']).decode('ascii').split())
    check({'gyro_cal','mag_cal','accel','gyro','mag','ambient_light','proximity','geomag_rv','game_rv','device_orient'}<=sensors and digest(reg)==before,
          'unexpected sensor inventory')
def stock(folder=CACHE):
    check(folder==folder.resolve() and (folder/PROGRAM).resolve()==folder/PROGRAM and
          (folder/PLIST).resolve()==folder/PLIST and digest(folder/PROGRAM)==BINARY_SHA and
          (folder/PROGRAM).stat().st_size==30931872 and digest(folder/PLIST)==JOB_SHA and
          digest(ids.C/'sysimage/rootfs'/PLIST)==JOB_SHA and not os.path.lexists(U/'sysroot-radio'/PROGRAM),
          'different stock 20F66 motion daemon or launch job')
    j=plistlib.loads((folder/PLIST).read_bytes())
    check(j['Label']=='com.apple.locationd' and j['ProgramArguments']==['/'+str(PROGRAM)] and
          'Program' not in j and j['RunAtLoad'] and all('com.apple.locationd.'+k in j['MachServices']
              for k in ('registration','synchronous','spi')),'unexpected locationd job')
    return j
def extract():
    doc=json.loads((ROOT/'evidence/p1/ipsw.json').read_bytes())
    m=doc['members']['rootfs.dmg']
    check(doc['build']=='20F66' and doc['device_class']=='d22ap' and m['member']=='096-04088-077.dmg' and
          ids.SOURCE.resolve()==ids.SOURCE and ids.SOURCE.stat().st_size==m['size'] and
          digest(ids.SOURCE)==m['sha256']==ids.IMAGE,'wrong original DMG')
    CACHE.parent.mkdir(mode=0o700,exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=CACHE.parent,prefix='.motion-') as t:
        src=Path(t)
        subprocess.run(['7z','x','-y',ids.SOURCE,PROGRAM,PLIST],cwd=src,check=True,stdout=subprocess.DEVNULL)
        stock(src)
        if not CACHE.exists():shutil.copytree(src,CACHE)
        stock()
    references()
    write_json(ROOT/'evidence/p1/motion-inputs-20F66.json',dict(build='20F66',image=ids.IMAGE,
        program=BINARY_SHA,job=JOB_SHA,bytes=(CACHE/PROGRAM).stat().st_size,vendor_proto=PROTO,reference=slpi.VAYU,
        reference_hashes=REFS,calibration_reset=False,location_requested=False,hid_tested=False))
def job():
    j=stock()
    j['ProgramArguments']=['/redwood/'+str(BIN)]
    for key in ('StartInterval','KeepAlive','LaunchEvents'):del j[key]
    return plistlib.dumps(j,fmt=plistlib.FMT_BINARY)
def compass_target():
    app=U/'sysroot-radio'/TARGET
    info=app/'Info.plist'
    program=app/'Compass'
    check(app.resolve()==app and digest(info)=='7512e272d817e529c071e815f3c26769fa8f05ff8cd31fddcec43afce5bca2ff' and
          digest(program)=='c0df32665588aa68e2560f7d8a8ef82d4fb2fc3d683547978a94cacd1a169281','different 20F66 compass')
    meta=plistlib.loads(info.read_bytes())
    check(meta['CFBundleIdentifier']=='com.apple.compass' and meta['CFBundleExecutable']=='Compass' and
          all(k in program.read_bytes() for k in (b'deviceMotion\0',b'startDeviceMotionUpdatesUsingReferenceFrame:\0',
             b'heading\0',b'gravity\0',b'magneticField\0')),'different compass API')
def selected(tree):
    binaries=[os.path.lexists(tree/f) for f in (PROBE,JOB,BIN)]
    check(len(set(binaries))==1 and (all(binaries) or not os.path.lexists(tree/COMPASS)),'incomplete motion image')
    return all(binaries)
def validate(tree,level=None):
    import passive_loc
    check(tree==U/'root-device' and tree.resolve()==tree and selected(tree),'motion image only')
    for rel,mode in ((PROBE,0o755),(HID,0o755),(JOB,0o644),(BIN,0o755)):
        path=tree/rel
        check(path.resolve()==path and path.is_file() and stat.S_IMODE(path.stat().st_mode)==mode,
              'motion image mode '+str(rel))
    fusion=b'P1heading: cycle=' in (tree/PROBE).read_bytes()
    compass=os.path.lexists(tree/COMPASS)
    paired=os.path.lexists(tree/'fw/adsp.mdt')
    check(paired==os.path.lexists(tree/'bin/av-playback') and (not paired or compass),'mixed audio and sensor workload')
    live=paired and b'p1_slpi=10\0' in (tree/COMPASS).read_bytes()
    light=os.path.lexists(tree/'bin/p1-light')
    if light:
        import light_inputs
        check(live,'light requires continuous service')
        light_inputs.validate(tree)
    if paired:
        import dual_dsp
        dual_dsp.validate(tree,10 if live else 9)
    if compass:
        compass_target()
        file=tree/COMPASS
        check((b'p1_slpi=10\0' if live else b'p1_slpi=9\0' if paired else b'p1_slpi=8\0') in file.read_bytes(),'different application scope')
        # The 20F66 virtual ALS service crashed backboardd in trial 192.
        # Keep the sensor stream, but never admit that old HID binary.
        check(b'IOHIDEventCreateAmbientLightSensorEvent' not in (tree/HID).read_bytes(),
              'unqualified ambient-light HID implementation')
        check(file.resolve()==file and file.is_file() and stat.S_IMODE(file.stat().st_mode)==0o755 and
              digest(file)==digest(PROBES/COMPASS.name) and b'P1bridge: ready=' in file.read_bytes() and
              (tree/INJECT).read_bytes()==(U/'root'/INJECT).read_bytes()+PAIR and fusion,'invalid compass adapter')
    check(compass==(b'P1launch: workspace=' in (tree/PROBE).read_bytes())==(b'P1lux: service=' in (tree/HID).read_bytes())
          and (compass or b'Compass' not in (tree/INJECT).read_bytes()),'wrong compass selection')
    check(fusion==(b'P1field: pairs=' in (tree/HID).read_bytes()) and
          (level is None or level==(10 if live else 9 if paired else 8 if compass else 7 if fusion else 6)),'incompatible motion consumer ABI')
    check(digest(tree/BIN)==BINARY_SHA and (tree/JOB).read_bytes()==job() and
          (tree/'etc/rc.jobs').read_bytes()==(passive_loc.light_jobs(tree) if light else (SOURCE/('rc-dual-dsp' if paired else 'rc-compass' if compass else 'rc-motion')).read_bytes()) and
          digest(tree/PROBE)==digest(PROBES/PROBE.name) and digest(tree/HID)==digest(PROBES/HID.name) and
          b'P1hid: worker=' in (tree/HID).read_bytes() and b'P1cm: result=' in (tree/PROBE).read_bytes() and
          b'locationd' not in (tree/'etc/inject.conf').read_bytes() and
          (tree/'fw/raphael-registry.bin').is_file(),'different motion job, device service or program')
def stage(tree):
    check(tree==U/'root-device' and tree.resolve()==tree and not selected(tree) and
          (tree/'etc/rc.jobs').read_bytes()==(SOURCE/'rc-device').read_bytes() and
          digest(tree/HID)==digest(U/'root'/HID),'expected normal device image')
    if not CACHE.exists():extract()
    content=job()
    paired=os.environ.get('P1_MOTION_REVISION') in ('159','160')
    compass=paired or os.environ.get('P1_MOTION_REVISION')=='158'
    check(paired==(os.environ.get('P1_DSP_PAIR')=='1'),'missing paired workload')
    if compass:
        compass_target()
        conf=tree/INJECT
        check(conf.resolve()==conf and conf.stat().st_nlink==1 and conf.read_bytes()==(U/'root'/INJECT).read_bytes()
              and conf.read_bytes().endswith(b'\n') and not os.path.lexists(tree/COMPASS),'unexpected injection file')
        with conf.open('ab') as f:f.write(PAIR)
        with (tree/COMPASS).open('xb') as f:f.write((PROBES/COMPASS.name).read_bytes())
        (tree/COMPASS).chmod(0o755)
    for rel,file in ((PROBE,PROBES/PROBE.name),(HID,PROBES/HID.name),(BIN,CACHE/PROGRAM),(Path('etc/rc.jobs'),SOURCE/('rc-dual-dsp' if paired else 'rc-compass' if compass else 'rc-motion'))):
        check((tree/rel).resolve()==tree/rel and file.resolve()==file,'unsafe motion stage path')
        (tree/rel).write_bytes(file.read_bytes())
        (tree/rel).chmod(0o755 if rel.suffix!='.jobs' else 0o644)
    with (tree/JOB).open('xb') as f:f.write(content)
    (tree/JOB).chmod(0o644)
    validate(tree)
if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--stage',type=Path)
    args=ap.parse_args()
    if args.stage:stage(args.stage.absolute())
    else:extract()
    print('Motion inputs verified. Stock 20F66 locationd, twelve vendor schemas, four pinned references.')
