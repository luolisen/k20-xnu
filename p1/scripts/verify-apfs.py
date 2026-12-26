#!/usr/bin/env python3
"""Compare the complete macOS source tree census to the XNU APFS library's Linux readback."""
from pathlib import Path
import os,sys,subprocess,runpy,hashlib,stat,collections,importlib.util,json,plistlib,time
from snapshot import check
from board import P
SRC=P/'src/raphael/tools/apfs'
C=Path('/Volumes/K20P1Build/build')
def digest(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
def expected(tree,manifest):
    spec=importlib.util.spec_from_file_location('compare',SRC/'check-image.py')
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.FNVSUM=str(P/'tools/bin/fnvsum')
    subprocess.run(['cc','-O2','-o',mod.FNVSUM,SRC/'fnvsum.c'],check=True)
    root=mod.mkapfs.read_tree(tree)
    if manifest:mod.mkapfs.apply_manifest(root,manifest)
    return mod.expected(root)
def retry_transport(attempt,rc,stamped,detail):
    # On 091 the two distinct Parallels RPC errors occurred back-to-back.
    # Never retry a guest reader result, a partial validation or any fsck error.
    rpc={'PrlJob_'+m+': Invalid argument. An invalid argument was passed.'
         for m in ('GetRetCode','GetResult')}
    return 0<=attempt<3 and rc!=0 and not stamped and detail.strip() in rpc

def verify(name):
    if name in ('system','system-radio'):
        tree=C/'userland'/('sysroot-radio' if name=='system-radio' else 'sysroot');manifest=C/'sysimage/p1.manifest'
    elif name=='smoke':
        tree=P/'out/qemu/root';manifest=None
    else:
        check(name in ('root-cli','root-basic','root-gui','root-diag','root-metal','root-perf','root-camera','root-radio','root-combined','root-device','root-data','root-field','root-store','root-audio','root-settings','root-camcycle','root-camgesture','root-camwatch','root-camfront'),'invalid image')
        tree=C/'userland'/(name if name in ('root-diag','root-metal','root-perf','root-camera','root-radio','root-combined','root-device','root-data','root-field','root-store','root-audio','root-settings','root-camcycle','root-camgesture','root-camwatch','root-camfront') else 'root');manifest=None
    check(tree.is_dir() and not tree.is_symlink(),'missing reference tree')
    image=P/f'out/ios/{name}.apfs'
    sha=digest(image)
    print(name,'bytes',image.stat().st_size,'sha256',sha,flush=True)
    stamp=P/f'logs/{name}.checked'
    stamp.unlink(missing_ok=True)
    # Parallels fails before entering the VM if stdout and stderr are the same pipe.
    out=P/f'logs/{name}.reader.stdout'; err=P/f'logs/{name}.reader.stderr'
    for attempt in range(4):
        with out.open('wb') as stdout,err.open('wb') as stderr:
            proc=subprocess.Popen(['prlctl','exec','Ubuntu26.04','/bin/bash','/media/psf/ExStorage/k20-xnu-p1/vm/check-image.sh',name],
                                  stdout=stdout,stderr=stderr)
            try:
                if not attempt:wanted=expected(tree,manifest)
            finally:
                rc=proc.wait()
        detail=out.read_text()+err.read_text()
        print(detail,end='',flush=True)
        if not retry_transport(attempt,rc,stamp.exists(),detail):break
        delay=1<<attempt
        print('Parallels job transport error. Retrying in',delay,'seconds.',flush=True)
        time.sleep(delay)
    check(rc==0 and stamp.is_file() and stamp.read_text().strip()==sha,'apfsck or kernel reader failed')
    lines=(P/f'logs/{name}.census').read_text().splitlines()
    got={l.split('\t')[0]:l for l in lines}
    check(len(lines)==len(got),'duplicate paths from kernel reader')
    different=sorted(p for p in got.keys()|wanted.keys() if wanted.get(p)!=got.get(p))
    for p in different[:6]: print('want',wanted.get(p),'got',got.get(p))
    check(not different,f'{len(different)} census mismatches')
    if name in ('system','system-radio'):
        for p in ['/sbin/launchd','/sbin/launchd.ios','/usr/lib/dyld','/System/Library/CoreServices/SpringBoard.app/SpringBoard','/System/Cryptexes/OS/usr/lib/libstdc++.dylib']:
            check(p in got,'missing '+p)
        check(sum(p.startswith('/System/Cryptexes/OS/System/Library/Caches/com.apple.dyld/dyld_shared_cache_arm64') for p in got)==43,'dyld count')
    elif name.startswith('root-'):
        import radio_pages
        if '/fw/p1-orbits.bin' in got:
            import loc_xtra
            check(name=='root-device' and got['/fw/p1-orbits.bin'].split('\t')[2:5]==['100644','0','0'],
                  'unexpected orbit input')
            loc_xtra.validate(tree)
        if '/bin/p1-light' in got:
            import light_inputs
            check(got['/bin/p1-light'].split('\t')[2:5]==['100755','0','0'],'wrong light service')
            if name=='root-store':
                import store_sense
                store_sense.validate(tree,compiled=True)
            else:
                check(name=='root-device' and '/bin/p1-motion' in got,'light outside sensor profile')
                light_inputs.validate(tree)
        if name=='root-store' and any(k in got for k in ('/sbin/locationd','/lib/libp1.compass.dylib',
                '/LaunchDaemons/com.apple.locationd.plist','/fw/raphael-registry.bin','/fw/slpi-raphael.fw','/bin/p1-motion')):
            import store_motion
            check(not image.stat().st_mode&0o077 and '/bin/p1-motion' not in got and
                  all('/'+str(n) in got and got['/'+str(n)].split('\t')[2:5]==[format(0o100000|mode,'o'),'0','0']
                      for n,mode in store_motion.MODES.items()),'wrong private store service or APFS mode')
            store_motion.validate(tree,compiled=True)
        else:
            if '/bin/p1-motion' in got or '/sbin/locationd' in got or '/LaunchDaemons/com.apple.locationd.plist' in got:
                import motion_inputs
                check(name=='root-device' and '/fw/raphael-registry.bin' in got and
                      all(got['/'+n].split('\t')[2:5]==['100755','0','0'] for n in ('bin/p1-motion','sbin/locationd')),
                      'motion workload outside RAM image')
                if '/lib/libp1.compass.dylib' in got:
                    check(got['/lib/libp1.compass.dylib'].split('\t')[2:5]==['100755','0','0'],'wrong compass library mode')
                motion_inputs.validate(tree)
            if '/fw/raphael-registry.bin' in got:
                import sensor_files
                check(name=='root-device' and '/fw/slpi-raphael.fw' in got and
                      got['/fw/raphael-registry.bin'].split('\t')[2:5]==['100600','0','0'] and
                      not image.stat().st_mode&0o077,'unexpected registry image or mode')
                sensor_files.validate(tree,sensor_files.build()[0])
            if '/fw/slpi-raphael.fw' in got:
                import slpi_inputs
                check(name=='root-device' and got['/fw/slpi-raphael.fw'].split('\t')[2:5]==['100644','0','0'],
                      'SLPI outside the sensor workload')
                pair='/fw/adsp.mdt' in got
                if pair:
                    check(all(p in got and got[p].split('\t')[2:5]==['100755','0','0'] for p in
                        ('/bin/av-playback','/bin/p1-motion','/lib/libp1.compass.dylib','/lib/HakiosAudio.driver/HakiosAudio')),
                        'incomplete paired sensor and audio image')
                    motion_inputs.validate(tree,10 if b'p1_slpi=10\0' in (tree/motion_inputs.COMPASS).read_bytes() else 9)
                slpi_inputs.validate(tree,slpi_inputs.verify()[0],pair)
        if '/sbin/fairplayd.H2' in got or '/LaunchDaemons/com.apple.fairplayd.H2.plist' in got:
            check(name=='root-audio' and '/bin/catalog' in got and '/identityservicesd.app' in got and
                  '/sbin/fairplayd.H2' in got and got['/sbin/fairplayd.H2'].split('\t')[2:5]==['100755','0','0'],
                  'stock catalog program outside its RAM workload')
        if '/bin/catalog' in got or '/identityservicesd.app' in got:
            import catalog
            check(name=='root-audio' and '/bin/catalog' in got,'catalog must use the audio RAM profile')
            catalog.verify(tree,True,b'/redwood/bin/catalog account' in (tree/'etc/rc.jobs').read_bytes())
        pages='/bin/radio-open' in got
        if pages:
            check(name=='root-audio' and '/bin/net-check' in got and
                  got['/bin/radio-open'].split('\t')[2:5]==['100755','0','0'],'unexpected Settings workload')
        if '/etc/rc.jobs' in got:radio_pages.verify(tree,pages)
        guarded='/bin/guard-open' in got
        if guarded:
            from camera_cycles import guarded_jobs
            from front_preview import jobs_for
            check(name in ('root-camcycle','root-camfront') and (tree/'etc/rc.jobs').read_bytes()==
                (jobs_for('/bin/cam-decode' in got) if name=='root-camfront' else guarded_jobs()) and
                digest(tree/'bin/guard-open')==digest(P/'out/probes/guard-open') and
                got['/bin/guard-open'].split('\t')[2:5]==['100755','0','0'],'unexpected guarded actions')
        elif '/etc/rc.jobs' in got:check(b'guard-open' not in (tree/'etc/rc.jobs').read_bytes(),'missing action guard')
        if '/bin/p1-nci' in got:
            import nfc_inputs
            check(name=='root-device' and got['/bin/p1-nci'].split('\t')[2:5]==['100755','0','0'],
                  'NCI helper outside the diagnostic image')
            nfc_inputs.client(tree)
        if '/bin/radio-state' in got:
            state=(tree/'bin/radio-state').read_bytes()
            if b'P1link:' in state:
                check(name in ('root-camcycle','root-camwatch','root-store','root-device','root-audio') and
                    b'P1vm:' in state and b'State:/Network/Global/DNS' in state and
                    digest(tree/'bin/radio-state')==digest(P/'out/probes/radio-state'),'unverified network observer')
        charts=('/bin/stream-test','/fw/p1-bars-0.mp4','/fw/p1-bars-1.mp4')
        probe='/bin/net-check' in got
        if probe:
            check(name=='root-audio' and all(k in got for k in charts) and
                got['/bin/net-check'].split('\t')[2:5]==['100755','0','0'] and
                digest(tree/'bin/net-check')==digest(P/'out/probes/net-check'),'unverified temporary URL probe')
        elif '/etc/rc.jobs' in got:
            check(b'net-check' not in (tree/'etc/rc.jobs').read_bytes(),'missing temporary URL probe')
        if any(k in got for k in charts):
            av=P/'out/probes/av-fixture'
            jobs=(Path(__file__).resolve().parents[1]/'src/rc-audio').read_bytes()
            check(name=='root-audio' and all(k in got and digest(tree/k[1:])==digest(av/Path(k).name)
                  for k in charts) and (tree/'etc/rc.jobs').read_bytes()==(radio_pages.jobs() if pages else
                  jobs+b'/redwood/bin/stream-test &\n'+(b'/redwood/bin/net-check &\n' if probe else b''))
                  and got[charts[0]].split('\t')[2:5]==['100755','0','0'] and
                  b'P1video:' not in (tree/'lib/libhakios.media.dylib').read_bytes(),'incorrect AVC diagnostic')
        elif '/etc/rc.jobs' in got:
            check(b'stream-test' not in (tree/'etc/rc.jobs').read_bytes(),'missing AVC diagnostic')
        if '/bin/av-mic' in got:
            import mic_service
            check(name=='root-audio' and got['/bin/av-mic'].split('\t')[2:5]==['100755','0','0'],
                  'incorrect AV microphone test image')
            mic_service.tree_inputs(tree)
        elif '/etc/rc.jobs' in got:
            check(b'/bin/av-mic' not in (tree/'etc/rc.jobs').read_bytes(),'missing AV microphone test')
        gl_check='/bin/gl-surfaces' in got
        reuse='/bin/gl-reuse' in got
        interop='/lib/p1.g7.gl.dylib' in got
        check((not interop or (name=='root-metal' and not reuse)) and
              ('/lib/p1.refresh.gl.dylib' in got)==(reuse or interop),'incomplete GL refresh comparison')
        if reuse:
            import gl_refresh
            check(not gl_check and name=='root-device' and all(got['/'+n].split('\t')[2:5]==['100755','0','0']
                  for n in gl_refresh.PROBES),'misplaced texture reuse client')
            gl_refresh.verify(tree)
        check(('/lib/p1.original.gl.dylib' in got)==gl_check,'incomplete GL comparison')
        if '/lib/libhakios.gl.dylib' in got:
            bridge=tree/'lib/libhakios.gl.dylib'
            check((b'P1plane:' in bridge.read_bytes())==('/bin/stream-test' in got),'wrong planar observer')
            if b'P1gl: grow frame=' in bridge.read_bytes():
                replacement=b'P1refresh:' in bridge.read_bytes()
                check(not replacement or name in ('root-perf','root-store'),'unexpected desktop refresh')
                if replacement and name=='root-store':
                    import store_graphics
                    store_graphics.verify(tree)
                ref='p1.refresh.gl.dylib' if replacement else 'libhakios.gl.dylib'
                check(digest(bridge)==digest(P/'out/probes'/ref) and
                      b'more textures with IOSurfaces' not in bridge.read_bytes(),'unverified dynamic EAGL bridge')
            if gl_check:
                check(name=='root-device' and '/fw/raphael-hall.bin' not in got and
                      digest(tree/'bin/gl-surfaces')==digest(P/'out/probes/gl-surfaces') and
                      digest(tree/'lib/p1.original.gl.dylib')=='79a5c1867e57d6c2b47f7e823ffeb8494cad5189718ed3e5974f057da79e4807'
                      and b'P1gl: grow frame=' in bridge.read_bytes() and
                      (tree/'etc/rc').read_text().splitlines()[-4:]==['/redwood/bin/wlan-check gate',
                      '/redwood/bin/gl-surfaces original','/redwood/bin/gl-surfaces candidate','exec /sbin/launchd.ios'],
                      'wrong GL reference or execution order')
        check(not gl_check or '/lib/libhakios.gl.dylib' in got,'missing candidate')
        perf=name=='root-perf'
        if name=='root-metal':
            import metal_probe
            metal_probe.validate()
            for key,(_,mode) in metal_probe.cross_files(tree/'bin/m2vtest').items():
                check(got['/'+key].split('\t')[2:5]==[format(0o100000|mode,'o'),'0','0'],'Metal mode '+key)
        else:
            check(not any(p in got for p in ('/bin/m2vtest','/lib/libvulkan_freedreno.dylib','/share/QuartzCore.metallib')),
                  'Metal diagnostic outside isolated root')
        check(('/bin/ui-drag' in got)==perf,'misplaced library gesture program')
        if '/lib/libhakios.sb.dylib' in got:
            check((b'kg.edu.alan.k20.library.query' in (tree/'lib/libhakios.sb.dylib').read_bytes())==perf,
                  'unexpected desktop query bridge')
        if perf:
            check(got['/bin/ui-drag'].split('\t')[2:5]==['100755','0','0'] and
                  digest(tree/'bin/ui-drag')==digest(P/'out/probes/ui-drag') and
                  (tree/'etc/rc.jobs').read_bytes()==(Path(__file__).resolve().parents[1]/'src/rc-perf').read_bytes(),
                  'invalid desktop gesture inputs')
        if '/lib/libp1.capture-defaults.dylib' in got:
            from store_camera import DEFAULTS,MEDIA,LICENSE
            check(name=='root-store' and got['/'+DEFAULTS].split('\t')[2:5]==['100755','0','0'] and
                  got['/'+LICENSE].split('\t')[2:5]==['100644','0','0'] and all(
                    digest(tree/k)==digest(P/'out/probes'/('store-av' if k==MEDIA else '')/Path(k).name) for k in (MEDIA,DEFAULTS)),
                  'wrong non-interactive media build')
        observer='/lib/libp1.camera-health.dylib' in got
        if '/etc/inject.conf' in got:
            conf=(tree/'etc/inject.conf').read_bytes()
            match=b'/redwood/lib/libp1.camera-health.dylib Camera'
            check(conf.splitlines().count(match)==int(observer) and
                  conf.count(b'libp1.camera-health')==int(observer),'inconsistent Camera UI observer')
        if observer:
            check(name in ('root-camcycle','root-camgesture','root-camwatch','root-camfront') and '/etc/inject.conf' in got and
                  got['/lib/libp1.camera-health.dylib'].split('\t')[2:5]==['100755','0','0'] and
                  digest(tree/'lib/libp1.camera-health.dylib')==digest(P/'out/probes/libp1.camera-health.dylib') and
                  conf==(C/'userland/root/etc/inject.conf').read_bytes()+match+b'\n' and len(conf)<512,
                  'misplaced Camera app monitor')
        if '/bin/cam-clock' in got:
            import camera_cycles as cycles
            check(observer and name=='root-camcycle' and
                  got['/bin/cam-clock'].split('\t')[2:5]==['100755','0','0'] and
                  digest(tree/'bin/cam-clock')==digest(P/'out/probes/cam-clock') and
                  (tree/'etc/rc.jobs').read_bytes() in [cycles.timed_jobs(v) for v in cycles.TIMED],
                  'unexpected preview timing binary or sequence')
        elif '/etc/rc.jobs' in got:check(b'cam-clock' not in (tree/'etc/rc.jobs').read_bytes(),'missing preview timer')
        gesture=name=='root-camgesture'
        check(('/bin/cam-gesture' in got)==gesture,'misplaced gesture tool')
        watch=name=='root-camwatch'
        if watch:
            from camera_watch import verify
            verify(tree)
        if name in ('root-camgesture','root-camcycle','root-store','root-camwatch','root-camfront'):
            media=(tree/'lib/libhakios.media.dylib').read_bytes()
            if b'P1sink:' in media or b'P1src:' in media:
                check((watch or name=='root-camcycle') and b'P1cpu:' in media and b'P1sink: frame' in media and b'P1src: n=' in media and
                      b'previewPTSDisplayedAtHostTime:allowingExtrapolation:' in media and
                      b'P1sink: ready methods=3 extrapolate=0' in media,'misplaced or incomplete preview sink probe')
            if b'P1cpu:' in media:
                check(b'P1cb:' in media and b'P1cpu: worker' in media,'unpaired worker trace')
            if b'P1cb:' in media:
                check(observer and (watch or (name=='root-camcycle' and '/bin/cam-clock' in got and
                      (tree/'etc/rc.jobs').read_bytes() in (cycles.timed_jobs(30),cycles.timed_jobs('rapid')))) and
                      digest(tree/'lib/libhakios.media.dylib')==digest(P/'out/probes/libhakios.media.dylib'),
                      'misplaced preview phase logger')
            check((b'kg.edu.alan.k20.camera.query' in (tree/'lib/libhakios.sb.dylib').read_bytes())==gesture,
                  'unexpected SpringBoard foreground gate')
            check((b'P1 NV12:' in media)==(gesture and b'Raphael preview SIMD:' in media) and
                  (b'P1 crop probe:' in media)==gesture and
                  (b'kg.edu.alan.k20.preview.active' in media)==gesture,'unexpected media inspection hook')
            if gesture:
                check(digest(tree/'bin/cam-gesture')==digest(P/'out/probes/cam-gesture') and
                      (tree/'etc/rc.jobs').read_bytes()==(Path(__file__).resolve().parents[1]/'src/rc-camgesture').read_bytes(),
                      'wrong gesture diagnostic')
            if '/fw/camera-imx586.isp' in got:
                import camera_tuning
                check((tree/'fw/camera-imx586.isp').read_bytes()==camera_tuning.build()[0] and
                      b'Raphael callback gaps:' in media,'camera tables or bridge')
        if '/bin/device-name' in got:
            check(name in ('root-settings','root-store') and got['/bin/device-name'].split('\t')[2:5]==['100755','0','0'] and
                  digest(tree/'bin/device-name')==digest(P/'out/probes/device-name'),'unexpected name initialization probe')
        front=False
        if name=='root-camfront':
            import front_preview
            front=front_preview.verify(tree)
        check(('/fw/raphael-camera-front-ready' in got)==front,'front camera exposure mismatch')
        check(('/fw/camera-s5k3t2.isp' in got)==front,'front camera tuning mismatch')
        check(('/bin/cam-files' in got)==(name=='root-camfront'),'camera media monitor profile mismatch')
        check('/bin/cam-decode' not in got or (name=='root-camfront' and
              got['/bin/cam-decode'].split('\t')[2:5]==['100755','0','0']),'unexpected decode tool')
        if name=='root-camfront':
            check(observer and guarded and '/fw/camera-imx586.isp' in got and
                  ('/fw/raphael-oem-lift' in got)==front and ('/fw/raphael-hall.bin' in got)==front and
                  (not front or (got['/fw/camera-s5k3t2.isp'].split('\t')[2:5]==['100644','0','0'] and
                  got['/fw/raphael-oem-lift'].split('\t')[2:5]==['100600','0','0'])) and
                  digest(tree/'lib/libhakios.media.dylib')==digest(P/'out/probes/libhakios.media.dylib'),'incomplete front root')
        if '/fw/raphael-press.bin' in got:
            check(name=='root-camfront' and front and
                  got['/fw/raphael-press.bin'].split('\t')[2:5]==['100600','0','0'],'misplaced press calibration')
        if '/fw/raphael-hall.bin' in got:
            check(got['/fw/raphael-hall.bin'].split('\t')[2:5]==['100600','0','0'],'private calibration permissions')
            if name=='root-audio':
                import front_wake
                check('/bin/net-check' in got and '/bin/radio-open' not in got and
                      '/fw/raphael-camera-front-ready' not in got,'unexpected commissioning volume')
                front_wake.verify()
            elif name=='root-camfront':
                check('/fw/raphael-camera-front-ready' in got,'missing front marker')
            elif name=='root-device' and '/fw/raphael-oem-lift' in got:
                import oem_lift
                check(got['/fw/raphael-oem-lift'].split('\t')[2:5]==['100600','0','0'] and
                      '/bin/net-check' not in got and '/bin/radio-open' not in got,'unexpected OEM lift root')
                oem_lift.verify()
            else:
                import lift_inputs
                check(name=='root-device','private calibration outside diagnostic root')
                lift_inputs.verify()
        check(not any(p.endswith(('/wifipw_test','/keychain_test','/network','/ssh_host_ed25519_key')) or '/nv-' in p for p in got),'sensitive file or diagnostic')
        for p in ['/etc/rc','/bin/hello_dyn','/sbin/init','/LaunchDaemons/com.apple.SpringBoard.plist']:check(p in got,p)
        if name in ('root-gui','root-diag','root-metal','root-perf','root-camera','root-radio','root-combined','root-device','root-data','root-field','root-store','root-audio','root-settings','root-camcycle','root-camgesture','root-camwatch','root-camfront'):
            for p in ('/lib/libhakios.gl.dylib','/lib/libOSMesa.8.dylib','/lib/libhakios.dylib','/lib/libhakios.sb.dylib'):
                check(got[p].split('\t')[2:5]==['100755','0','0'],'unusable runtime library '+p)
            for p in ('/lib/HakiosAudio.driver/Info.plist','/xpc/extensions.plist','/xpc/extensions.plist.sig'):
                if p in got:check(got[p].split('\t')[2:5]==['100644','0','0'],'unreadable service metadata '+p)
        if name=='root-camfront':
            av='/fw/adsp.mdt' in got
            check(av==('/bin/cam-decode' in got and b'P1auddec: buffers=' in (tree/'bin/cam-decode').read_bytes()),
                  'camera audio decoder does not match staged firmware')
            if av:
                import mic_service
                mic_service.camera_tree(tree)
        if name in ('root-audio','root-store') or (name=='root-camfront' and '/fw/adsp.mdt' in got):
            import audio_inputs
            for fw in audio_inputs.plan():
                check('/fw/'+fw.name in got and digest(tree/'fw'/fw.name)==digest(fw),'audio firmware '+fw.name)
        if name=='root-store':
            if '/fw/camera-imx586.isp' in got:
                from store_camera import validate
                validate(tree)
            import store_sense
            check('/bin/device-name' in got and '/bin/av-playback' not in got and
                  (tree/'etc/rc.jobs').read_bytes()==store_sense.jobs('/bin/p1-light' in got),
                  'unexpected store initialization')
            check(got['/lib/HakiosAudio.driver/HakiosAudio'].split('\t')[2:5]==['100755','0','0'],'audio plugin mode')
        if name in ('root-field','root-store'):
            for p in ('/bin/data-check','/bin/wlan-check','/bin/radio-state','/fw/raphael-camera-rear-only',
                      '/fw/raphael-imx586.table','/LaunchDaemons/com.apple.wifid.plist','/LaunchDaemons/com.apple.bluetoothd.plist'):
                check(p in got,'missing field component '+p)
            rc=(tree/'etc/rc').read_text().splitlines()
            check(rc[-3:]==['/redwood/bin/data-check','/redwood/bin/wlan-check gate','exec /sbin/launchd.ios'],'PID 1 gate order')
            check(digest(tree/'sbin/init')==digest(P/'out/probes/init-data'),'wrong persistence init')
        for p in (tree/'LaunchDaemons').glob('*.plist'):
            check(not p.stat().st_mode&0o022 and plistlib.loads(p.read_bytes()).get('Label'),'invalid launchd job '+p.name)
    report={'image':name+'.apfs','bytes':image.stat().st_size,'sha256':sha,'apfsck':'clean','xnu_census':len(got),'differences':len(different)}
    print(json.dumps(report),flush=True)
    (image.parent/(name+'.verified.json')).write_text(json.dumps(report,indent=2)+'\n')
if __name__=='__main__':verify(sys.argv[1])
