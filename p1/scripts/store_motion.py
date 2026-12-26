"""Passive Raphael motion inputs for store AV. No motor, auto-launch or sound fixture."""
import argparse,hashlib,json,os,re,stat
from pathlib import Path
from snapshot import ROOT,check
from ios_images import digest
from pack_ram import P
from store_root import U,POOL
import motion_inputs as m,sensor_files,slpi_inputs,store_sense

OUTPUT=P/'out/probes/store-motion'
FIRMWARE=Path('fw')/slpi_inputs.FILE
REGISTRY=Path('fw')/sensor_files.FILE
SOURCES=(FIRMWARE,REGISTRY,m.BIN,m.JOB,m.COMPASS)
MODES={FIRMWARE:0o644,REGISTRY:0o600,m.BIN:0o755,m.JOB:0o644,m.COMPASS:0o755,m.HID:0o755}
def selected(tree):
    flags=[os.path.lexists(tree/f) for f in SOURCES]
    check(len(set(flags))==1,'incomplete store motion volume')
    return all(flags)
def inputs():
    m.compass_target()
    fw,info=slpi_inputs.verify()
    registry,counts=sensor_files.build()
    check(len(registry)>0 and counts==[158,41,1,4] and info['firmware']['packed_sha256']==hashlib.sha256(fw).hexdigest(),
          'different sensor references')
    return {FIRMWARE:fw,REGISTRY:registry,m.JOB:m.job(),m.BIN:(m.CACHE/m.PROGRAM).read_bytes()}
def validate(tree,*,compiled=False):
    from store_camera import AV_LINE,DEFAULTS
    check(tree.resolve()==tree and (tree==U/'root-store' or
          (tree.parent==POOL and re.fullmatch(r'[0-9a-f]{64}',tree.name))) and selected(tree),'wrong motion tree')
    sense=store_sense.selected(tree)
    output=store_sense.OUTPUT if sense else OUTPUT
    check((tree/'etc/rc.jobs').read_bytes()==store_sense.jobs(sense) and
          (tree/'fw/adsp.mdt').is_file() and (tree/DEFAULTS).is_file() and
          (tree/m.INJECT).read_bytes()==(U/'root'/m.INJECT).read_bytes()+AV_LINE+m.PAIR and
          len((tree/m.INJECT).read_bytes())<512 and
          not any(os.path.lexists(tree/f) for f in (m.PROBE,'bin/av-playback','bin/av-mic','bin/net-check',
            'fw/network','fw/raphael-hall.bin','fw/raphael-oem-lift','fw/raphael-camera-front-ready','fw/raphael-press.bin')),
          'unexpected store action, binding or private fixture')
    expected=inputs()
    for rel,mode in MODES.items():
        f=tree/rel
        check(f.resolve()==f and f.is_file() and f.stat().st_nlink==1 and stat.S_IMODE(f.stat().st_mode)==mode,
              'unexpected store component mode '+str(rel))
        if rel in expected:check(f.read_bytes()==expected[rel],'wrong motion reference '+str(rel))
        elif compiled:check(digest(f)==digest(output/f.name),'wrong motion binary '+str(rel))
    hid=(tree/m.HID).read_bytes();compass=(tree/m.COMPASS).read_bytes()
    check(all(k in hid for k in (b'P1hid: worker=',b'P1field: pairs=',b'kern.p1_motion',b'P1lux: service=')) and
          b'IOHIDEventCreateAmbientLightSensorEvent' not in hid and
          all(k in compass for k in (b'com.apple.compass',b'P1bridge: ready=',b'p1_slpi=12\0' if sense else b'p1_slpi=11\0',
            b'var_hfs=ufs_darwin_data',b'p1_av=2',b'p1_slim=10')) and b'p1_slpi=10\0' not in compass,
          'different compass scope or unqualified ALS HID')
    verified={str(k):digest(tree/k) for k in MODES if k!=REGISTRY}
    if sense:verified.update(store_sense.validate(tree,compiled=compiled))
    return verified
def verify_inputs(tree,kernel):
    validate(tree,compiled=True)
    raw=kernel.read_bytes()
    if store_sense.selected(tree):store_sense.verify_inputs(tree,raw)
    check(all(x in raw for x in (b'P1service: streaming=',b'P1pair: attached=',b'P1service: ticks=',
             b'P1pair: joined=',b'P1motion: tick=',b'slpi-raphael.fw',b'raphael-registry.bin',b'p1_motion')),
          'missing motion support')
    ref=json.loads((ROOT/'evidence/p1/slpi-device-195.json').read_bytes())
    doc=json.loads((ROOT/'evidence/p1/ios-195.json').read_bytes())
    check(ref['run']==doc['run'] and ref['root_sha256']==doc['root_sha256']==digest(P/'out/validated/ios-195/root-device.apfs') and
          ref['kernel_sha256']==doc['kernel_sha256']==digest(P/'out/validated/ios-195/kernel.macho') and
          doc['manual_return_verified'] and ref['clean_link'] and ref['ssc']['clean'] and ref['rpc']['clean'] and
          ref['service']['passed_finite_hid_window'] and ref['service']['passed_finite_kernel_window'] and
          ref['service']['disable_replies']==10 and ref['dual_dsp']['audio_stopped'] and
          ref['motion']['changing_native_streams']==['accel','gyro','mag'] and ref['compass']['magnetic_data_read'],
          'motion reference not qualified')
def stage(tree):
    import store_camera
    check(tree==U/'root-store' and tree.resolve()==tree and not selected(tree) and
          (tree/'etc/rc.jobs').read_bytes()==(m.SOURCE/'rc-store').read_bytes() and
          (tree/m.INJECT).read_bytes()==(U/'root'/m.INJECT).read_bytes()+store_camera.AV_LINE and
          digest(tree/m.HID)==digest(U/'root'/m.HID),'expected original store AV inputs')
    blobs=inputs()
    sense=os.environ.get('P1_STORE_SENSE','0')=='1'
    output=store_sense.OUTPUT if sense else OUTPUT
    for k in (m.HID,m.COMPASS):
        f=output/k.name
        check(f.resolve()==f and f.is_file(),'missing release motion component')
        blobs[k]=f.read_bytes()
    for rel,data in blobs.items():
        dst=tree/rel
        check(dst.resolve()==dst and (rel!=m.HID or dst.stat().st_nlink==1),'unsafe motion destination')
        with dst.open('wb' if rel==m.HID else 'xb') as f:f.write(data)
        dst.chmod(MODES[rel])
    f=tree/m.INJECT
    check(f.resolve()==f and f.stat().st_nlink==1,'unsafe injection table')
    with f.open('ab') as out:out.write(m.PAIR)
    if sense:store_sense.stage(tree)
    validate(tree,compiled=True)
    store_camera.validate(tree)
def runtime(directory):
    """Verify a complete, passive boot interval and the matching shutdown."""
    import dual_dsp_device as dual,slpi_device as inspect
    from field_link import reads
    from camera_cycles import HEAD,RING
    terminal=(directory/'kernel.log').read_bytes()
    if (directory/'installed-package').is_file():
        files=sorted(directory.glob('live-*.log'),key=lambda f:int(f.stem[5:]))
        if (directory/'before-stop.log').is_file():files.append(directory/'before-stop.log')
    else:files=reads(directory,directory)
    check(files and all(f.resolve()==f and f.is_file() for f in files),'no motion captures')
    # The last USB copy can race a wrapping console. Only the independent
    # terminal read may corroborate every replaced byte of that snapshot.
    raw,omitted=inspect.continuous(files,terminal)
    before,mark,block=terminal.partition(b'== KERNEL LOG ==\n')
    end,sep,kmsg=block.partition(b'\n--- kernel message buffer ---\n')
    check(mark and sep and kmsg.endswith(b'== END OF LOG ==\n'),'no complete terminal read')
    if len(end)==HEAD+RING:raw,coverage=dual.finish(raw,terminal)
    else:
        check(len(raw)<len(end)<HEAD+RING and end.startswith(raw),'no exact terminal overlap')
        coverage=dict(live_bytes=len(raw),terminal_overlap=len(raw),terminal_new_bytes=len(end)-len(raw))
        raw=end
    coverage.update(files=len(files),bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest(),
                    terminal_sha256=hashlib.sha256(terminal).hexdigest(),omitted_redundant_reads=omitted)
    text=raw.decode('utf8','replace').replace('\r','')
    final=terminal.decode('utf8','replace').replace('\r','')
    text,proof=dual.separate(text,final)
    coverage['interleaved_status_records']=proof
    check('panic(cpu' not in text and 'System shell "com.apple.springboard" finished startup' in text and
          not any(k in text for k in ('P1cm:','P1launch:','K20/P1 playback ','P1slpi: rejected',
                'P1slpi: worker unavailable','P1front: reserved sensor=')),'unexpected store workload')
    detail=inspect.parse(text,slpi_inputs.verify()[0],11)
    a,memory,sensor,restored=dual.events(text.split('P1pair: joined=')[0])
    joined=dual.one(text,r'P1pair: joined=1 active=0 link=0 held=0')
    stop=dual.one(text,r'adsp: the audio DSP is off:.*and TrustZone has shut it down.*')
    check(joined.start()<stop.start() and text.count('P1pair:')==5 and
          'sound: THE AUDIO STREAM GOES THROUGH CONTEXT %d of the SMMU,'%a['audio_cb'] in text and
          'match register %d sends stream 0x1b21 through it'%a['audio_slot'] in text,'audio route or shutdown order')
    dma=detail['rpc']['translation']
    check((dma['index'],dma['context'])==(sensor['sensor_slot'],sensor['sensor_cb']),'sensor route mismatch')
    motion=detail['motion'];ssc=detail['ssc'];compass=detail['compass']
    check(not motion['control_probe_started'] and not compass['request'],'unexpected diagnostic producer')
    sense=bool(re.search(r'(?m)^cmdline: .*\bp1_slpi=12(?: |$)',final))
    check(sense==('P1ambient: store=' in text) and sense==('P1act: store=' in text),'wrong ambient or actuator profile')
    return dict(**({'sense':store_sense.runtime(text)} if sense else {}),
        coverage=coverage,service=detail['service'],shutdown=detail['shutdown'],
        clean_link=detail['clean_link'],rpc_clean=detail['rpc']['clean'],registry_read=detail['rpc']['files_served'],
        ssc_clean=ssc['clean'],endpoint=ssc['endpoint'],changing_streams=ssc['changing_streams'],
        disabled=sum(v['disable']==v['reply']==1 and not (v['result'] or v['error']) for v in ssc['streams'].values()),
        quality=motion['quality'],calibration=motion['calibration'],hid_created=motion['hid_created'],hid_last=motion['hid_last'],
        locationd_spawns=motion['locationd_spawns'],backboardd_spawns=compass['backboardd_spawns'],
        fault_records=compass['known_fault_records'],compass_launches=compass['launchd_spawns'],
        audio=a,sensor=sensor,release=restored,sensor_joined=True,audio_stopped=True,
        automatic_tests=False,compass_display_verified=False,native_app_callbacks_measured=False)

def ready(facts):
    names={'accel','gyro','mag'}
    return (('sense' not in facts or store_sense.ready(facts['sense'])) and
            all(facts[k] for k in ('clean_link','rpc_clean','ssc_clean','registry_read','sensor_joined','audio_stopped'))
            and all(facts['shutdown'].values()) and facts['endpoint']['opened']==facts['endpoint']['closed']==22
            and facts['disabled']==facts['service']['disable_replies']==facts['service']['active_streams']==10
            and facts['backboardd_spawns']==1 and facts['locationd_spawns']==1 and not facts['fault_records']
            and not facts['automatic_tests'] and names<=set(facts['changing_streams'])
            and all(facts['hid_created'].get(k) and facts['quality'][k]['published']>1
                 and facts['hid_last'][k]['sent']>1 and facts['hid_last'][k]['errors']==0 for k in names))

if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--stage',type=Path,required=True)
    stage(ap.parse_args().stage.absolute())
    print('Verified passive store AV + motion inputs, private read-only registry, no automatic test actions.')
