"""Build and check the separate, non-installable Camera.app switch trial."""
import json,os,sys,re
from pathlib import Path
from snapshot import ROOT,PRIVATE,check
from pack_ram import P,S
from store_root import U,matches_image
from ios_images import digest
import front_survey as survey,front_return as repair,oem_lift as oem
import camera_tuning as tuning

TREE=U/'root-camfront'
JOBS=ROOT/'p1/src/rc-camfront'
READY='raphael-camera-front-ready'
def jobs_for(decode):
    jobs=JOBS.read_bytes()
    tail=b'/redwood/bin/hello_dyn K20-P1-front-complete'
    check(jobs.count(tail)==1 and b'cam-decode' not in jobs,'unexpected camera test tail')
    return jobs.replace(tail,b'/redwood/bin/cam-decode\n'+tail) if decode else jobs
def files():
    return {oem.lift.NAME:(survey.packet(),0o600),oem.MARKER:(oem.marker(),0o600),
            READY:(b's5k3t2-preview\n',0o644)}
def prepare(path):
    from front_photo import preference
    from camera_save_abi import verify as save_abi
    import front_press
    preference();save_abi()
    check(path==TREE/'fw' and path.resolve()==path and path.is_dir(),'expected dedicated front volume')
    watch=os.getenv('P1_FRONT_WATCH','0')
    dual=os.getenv('P1_DUAL_REAR','0')
    capture_rear=os.getenv('P1_CAPTURE_RACE') in ('3','4')
    check(dual in ('0','1') and (dual=='0' or (capture_rear and watch=='1')),'unexpected manual front access')
    rear=capture_rear and dual=='0'
    check(watch in ('0','1') and not (rear and watch=='1'),'unexpected pressure profile')
    if rear:return
    tuning.stage(path,front=True)
    inputs=files()
    if watch=='1':inputs[front_press.NAME]=(front_press.packet(),0o600)
    for name,(data,mode) in inputs.items():
        f=path/name
        with f.open('xb') as out:out.write(data)
        f.chmod(mode)
        check(f.read_bytes()==data,'changed front input')
def verify(tree):
    check(tree==TREE and tree.resolve()==tree,'expected front tree')
    def read(path):
        f=tree/path
        check(f.is_file() and f.resolve()==f,'missing '+path)
        return f.read_bytes()
    ui=read('lib/libp1.camera-health.dylib')
    rear=b'P1race: rear-only' in ui
    dual=b'P1race: dual-rear' in ui
    check(not (rear and dual),'ambiguous camera workload')
    if rear:
        check(b'p1flip: send=' not in ui and b'CAMFlipButton' not in ui and
              ((b'P1race: well ' in ui) != (b'P1race: keep finder ' in ui)) and
              not any(os.path.lexists(tree/'fw'/k) for k in
                (READY,oem.lift.NAME,oem.MARKER,tuning.FRONT_TARGET,'raphael-press.bin')),'mixed rear capture workload')
    else:
        for name,(data,mode) in files().items():
            check(read('fw/'+name)==data and (tree/'fw'/name).stat().st_mode&0o777==mode,'wrong '+name)
        import front_press
        if os.path.lexists(tree/'fw'/front_press.NAME):
            check(read('fw/'+front_press.NAME)==front_press.packet() and
                  (tree/'fw'/front_press.NAME).stat().st_mode&0o777==0o600,'different pressure calibration')
        if dual:
            check(b'p1flip: send=' not in ui and b'CAMFlipButton' not in ui and
                  (tree/'fw'/front_press.NAME).is_file() and
                  ((b'P1race: well ' in ui) != (b'P1race: keep finder ' in ui)),'invalid manual front access')
        else:
            check(b'p1flip: send=' in ui and b'CAMFlipButton' in ui,'missing camera switch control')
    for front,name in ((False,tuning.TARGET),) if rear else ((True,tuning.FRONT_TARGET),(False,tuning.TARGET)):
        check(read('fw/'+name)==tuning.build(front=front)[0],'wrong '+name)
    avc=b'P1avc: registered status=' in read('lib/libhakios.media.dylib')
    check(avc==os.path.lexists(tree/'bin/cam-decode'),'mismatched AVC/decoder workload')
    if avc:
        check(read('bin/cam-decode')==(P/'out/probes/cam-decode').read_bytes() and b'P1decode: frames=' in read('bin/cam-decode')
              and b'P1format: preference=' in ui,'unmatched AVC reader or recording format')
    check(read('fw/raphael-camera-rear-only')==b'rear-only\n' and
          read('etc/rc.jobs')==jobs_for(avc) and
          read('etc/inject.conf')==(U/'root/etc/inject.conf').read_bytes()+
               b'/redwood/lib/libp1.camera-health.dylib Camera\n','unexpected front preview workload')
    check(not any(os.path.lexists(tree/'bin'/k) for k in ('radio-open','net-check','cam-gesture','stream-test','cam-clock')),
          'unrelated foreground actions')
    check(all(k in read('lib/libhakios.media.dylib') for k in (b'P1front: reserved sensor=',b'P1front: graph sensor=',
          b'Raphael prefetch drained:',b'Raphael 1080p preview:',b'Raphael preview SIMD:')),
          'missing preview bridge')
    check(all(k in read('lib/libp1.camera-health.dylib') for k in
          (b'kern.hakios.p1_ui_taken',b'p1flip: view us=')),
          'missing foreground check')
    check(all((tree/'bin'/p).is_file() for p in ('camera_avtest','guard-open','battery_test','rwtouch','cam-files')),'missing tools')
    check(read('bin/cam-files')==(P/'out/probes/cam-files').read_bytes() and
          all(k in read('lib/libp1.camera-health.dylib') for k in (b'p1mirror: initial=',b'P1graph:',b'P1save:')),'incomplete camera diagnostics')
    return not rear
def check_image(image):
    verify(TREE)
    check(image.name=='root-camfront.apfs' and matches_image(TREE,image),'front volume changed')
    x=json.loads((ROOT/'evidence/p1/ios-144.json').read_bytes())
    check(x['run']=='20261220T111023Z' and x['manual_return_verified'] and x['returned_store']['installed_slot_verified']
          and x['hall']['return_only']['passed'] and x['hall']['return_only']==repair.result(
             (PRIVATE/'runs'/x['run']/'kernel.log').read_text(errors='replace')),'unverified mechanical return history')
    k=(S/'build/artifacts/kernel.macho').read_bytes()
    if (TREE/'fw/raphael-press.bin').exists():
        check(b'P1press: observing ' in k and b'P1press: armed ' in k and b'RPPRES01' in k,
              'missing pressure observer or calibration binding')
    check(all(x in k for x in (b'p1front: cycle=',b'cam_front_session',b'raphael-front: persistent read=',b'P1mediaTrap:')),
          'front preview driver missing')
def args(cmd,dest,small):
    parts=cmd.split()
    check(small.name=='root-camfront.apfs' and (dest/'from-store.json').is_file() and
          (dest/'front-preview').read_bytes()==b's5k3t2\n' and
          all(parts.count(x)==1 for x in ('cam=5','cam_session=1','cam_af=3','modem=0','adsp=0','ufs_write=0',
              'p1_rmtfs=1','touch_lat=1','cam_warmup=4')) and
          not any(x.startswith(('cam_front','cam_hall','p1_bus=','p1_cycle=','p1_retract=','p1_ui_guard=',
                                'loader_return_after=','p1_join=','var_hfs=','p1_camdiag=','systrace=')) for x in parts),
          'invalid camera preview arguments')
    return cmd+' cam_front_session=1 p1_ui_guard=1 p1_camdiag=1'
if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='prepare':prepare(Path(sys.argv[2]).absolute())
    elif len(sys.argv)==2 and sys.argv[1]=='verify':verify(TREE)
    else:raise SystemExit(2)
