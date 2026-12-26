"""Recheck the held-back candidate or a completed local boot. Never accesses USB."""
import argparse,hashlib,json,os,re
from pathlib import Path
from snapshot import ROOT,PRIVATE,check
from store_recovery import write_json
from ios_images import digest,verified
import store_motion,store_package,store_candidate,store_live,store_camera
import camera_cycles as cam,dual_dsp_device as pair,slpi_device,slpi_inputs,bootline,offline_file
from field_link import reads

def feeder(raw):
    console,mark,tail=raw.decode('utf8','replace').replace('\r','').partition('\n--- kernel message buffer ---\n')
    check(mark and '== END OF LOG ==' in tail,'terminal console missing')
    m=pair.one(console,r'sound: the feeder stops: (\d+) periods written \((\d+) could not be sent\), (\d+) given back \((\d+) with an error\), (\d+) underflows; from iOS (\d+) frames came, (\d+) went to the DSP, (\d+) of silence filled in')
    n,failed,done,errors,under,ios,fed,silence=map(int,m.groups())
    check(not (failed or errors or under) and 0<=n-done<=8 and ios==fed and 960*n==fed+silence,'audio frame accounting')
    join=pair.one(console,r'P1pair: joined=1 active=0 link=0 held=0')
    off=pair.one(console,r"sound: everything of the sound's is stopped and put back.*")
    stop=pair.one(console,r'adsp: the audio DSP is off:.*and TrustZone has shut it down.*')
    check(join.start()<m.start()<off.start()<stop.start(),'invalid audio teardown order')
    for event in (join,m,off,stop):
        pair.one(tail,r'\[ *\d+\.\d+\]: '+re.escape(event.group()))
    return dict(periods=n,returned=done,in_flight=n-done,unsent=failed,errors=errors,underflows=under,
                ios_frames=ios,fed_frames=fed,silence_frames=silence,audibility_tested=False)

def gap(d):
    """A separate failure record. No eligible(), package or store-candidate output."""
    check((d/'candidate.json').is_file() and (d/'returned-store.json').is_file(),'incomplete candidate')
    rec=store_candidate.verify_payload(d,verified('root-store'),verified('system-radio'))
    check(rec==json.loads((d/'candidate.json').read_bytes()) and rec.get('motion'),'different candidate')
    fs=reads(d,d);terminal=(d/'kernel.log').read_bytes()
    parts=list(cam.sequences(fs))
    check(len(parts)==2 and len(parts[0])<cam.HEAD+cam.RING and len(parts[1])>=cam.RING,'not a startup gap')
    a,b=parts
    pivot=next(i for i,p in enumerate(fs) if len(p.read_bytes().partition(cam.LIVE)[2])==cam.HEAD+cam.RING)
    check(pivot>0 and list(cam.sequences(fs[:pivot]))==[a] and list(cam.sequences(fs[pivot:]))==[b] and
          all(p.read_bytes().partition(cam.LIVE)[2][:cam.HEAD]==a[:cam.HEAD] for p in fs[pivot:]),'inconsistent capture')
    z,coverage=pair.finish(b,terminal,static_head=a[:cam.HEAD])
    text=(a[:a.rfind(b'\n')+1]+b'\n[unobserved interval]\n'+z[z.index(b'\n')+1:]).decode('utf8','replace').replace('\r','')
    text,proof=pair.separate(text,terminal.decode('utf8','replace').replace('\r',''))
    detail=slpi_device.parse(text,slpi_inputs.verify()[0],11)
    coverage.update(entire_live_history=False,interleaved_status_records=proof,
        windows=[dict(bytes=len(x),sha256=hashlib.sha256(x).hexdigest()) for x in parts],
        gap_between_snapshot_seconds=[int(f.stem[5:]) for f in fs[pivot-1:pivot+1]],
        terminal_sha256=hashlib.sha256(terminal).hexdigest())
    line=bootline.observed(store_candidate.args_for(Path('root-store.apfs'),**store_package.camera_options(rec)),terminal)
    rb=json.loads((d/'readback.json').read_bytes())
    check(rb['sha256']==digest(d/'inline.pack') and rb['fsck'] and rb['bytes']==(d/'inline.pack').stat().st_size,
          'wrong returned HFSX')
    report=dict(trial=d.name,eligible_for_release=False,reason='No exact overlap during desktop launch',
        coverage=coverage,bootline=line,artifacts=rec,drive=offline_file.live_info(d),readback=rb,
        sensor_shutdown=detail['shutdown'],service=detail['service'],endpoint=detail['ssc']['endpoint'],
        audio=feeder(terminal),av=store_camera.av_trial_runtime(d),returned_store=json.loads((d/'returned-store.json').read_bytes()))
    write_json(ROOT/f'evidence/p1/store-motion-gap-{d.name}.json',report)
    print('Retained separate windows only',coverage['gap_between_snapshot_seconds'],'not eligible for release')

def checked(d,installed):
    terminal=(d/'kernel.log').read_bytes()
    info=store_motion.runtime(d)
    check(store_motion.ready(info),'service health or resource return failed')
    if installed:
        package=(d/'installed-package').read_text().strip()
        base,meta=store_package.verify(package,False)
        check(store_package.camera_options(meta).get('motion') and
              (d/'token-ok').is_file() and not (d/'ios.xnup').exists(),'not an automatic motion release')
        facts=store_live.summary(d)
        store_live.verify_start(facts);store_live.clean_stop(facts)
        check(facts['no_host_payload'] and facts['host_power_ack'] and facts['device_name']['preserved'] and
              facts['audio_sink'] and facts['audio_cleanup'] and facts['shutdown_dsp'] and
              facts['bt_transport'] and facts['bt'] and facts['en0'] and facts['sim_ready'] and
              not (facts['automatic_tone'] or facts['audio_fault'] or facts['camera']['fault']),'incomplete store boot')
        line=bootline.observed((base/'args.txt').read_text().strip(),terminal)
        av=store_camera.av_trial_runtime(d,installed=True)
    else:
        facts=store_candidate.evidence(d,verified('root-store'),verified('system-radio'),fsck=True)
        store_candidate.eligible(facts)
        check(facts==json.loads((ROOT/f'evidence/p1/store-candidate-{d.name}.json').read_bytes()) and
              info==facts['motion_runtime'],'different candidate proof')
        package=facts['package'];line=facts['bootline'];av=facts['av_runtime']
    check(store_camera.av_ready(av),'media stack not ready')
    text=b'\n'.join(p.read_bytes() for p in d.glob('*.log')).decode('utf8','replace')
    camera=store_camera.runtime(text)
    check(camera['warmup']==[4] and camera['tuning_loaded'] and camera['rear_registered'] and
          camera['sensor_sessions'] and camera['sensor_sessions']==camera['clean_sessions'] and not camera['fault'],
          'incomplete rear prewarming')
    gl=sorted(set(tuple(map(int,p)) for p in re.findall(r'hakios-gl: after (\d+) frames:[^\n]*; (\d+) errors',text)))
    check(gl and max(x[1] for x in gl)==0,'missing GL progress or errors')
    report=dict(run=d.name,installed=installed,package=package,bootline=line,io=facts['io'],camera=camera,
        gl_last=gl[-1],audio=feeder(terminal),av=av,service=info,verified=True,
        scope='Passive startup and orderly stop only. No automatic recording, audio fixture, network credentials, motor or user sign-in.')
    write_json(ROOT/f'evidence/p1/store-motion-checked-{d.name}.json',report)
    print('checked',d.name,'installed',installed,'HID sent',[v['sent'] for v in info['hid_last'].values()],
          'audio',report['audio']['fed_frames'],'GL',gl[-1],'bytes',facts['io']['checked'])

if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('kind',choices=('gap','candidate','installed'))
    ap.add_argument('run');args=ap.parse_args()
    check(re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',args.run),'invalid run')
    d=PRIVATE/'runs'/args.run
    check(d.resolve()==d and d.is_dir() and (d/'kernel.log').resolve()==d/'kernel.log','invalid folder')
    if args.kind=='gap':gap(d)
    else:checked(d,args.kind=='installed')
