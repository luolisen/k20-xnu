"""Match production camera components to the uninstrumented Camera.app trial."""
import argparse,json,os,re,subprocess,tempfile
from pathlib import Path
from snapshot import ROOT,PRIVATE,check
from ios_images import digest,verified
from pack_ram import P,S
from store_recovery import write_json

DIAG=(b'P1video:',b'P1cb:',b'P1cpu:',b'P1sink:',b'P1src:',b'p1camui:',b'P1 focus observer',b'P1 focus ingress:',b'P1 focus notification:',b'P1 focus feedback:',
      b'P1 AF completion:',b'P1 AF pipeline:',b'P1 control event:',b'P1 crop probe:',b'P1 NV12:',b'P1 camera foreground',
      b'kg.edu.alan.k20.camera.',b'kg.edu.alan.k20.preview.active',
      b'kg.edu.alan.k20.library.',b'p1ui:',b'p1trace:',b'p1path:',b'p1sb:',b'p1today:')
MEDIA='lib/libhakios.media.dylib'
SB='lib/libhakios.sb.dylib'
ISP='fw/camera-imx586.isp'
TABLE='fw/raphael-imx586.table'
REAR='fw/raphael-camera-rear-only'
DEFAULTS='lib/libp1.capture-defaults.dylib'
LICENSE='etc/OpenH264-2.7.0.txt'
AUDIO='lib/HakiosAudio.driver/HakiosAudio'
AV_FILES=(DEFAULTS,LICENSE,AUDIO)
AV_LINE=b'/redwood/lib/libp1.capture-defaults.dylib Camera\n'

def verify_av_inputs(files,kernel):
    """Compare the assembled files to the build outputs, and replay the trial bindings."""
    from store_root import U
    for n,src in ((DEFAULTS,P/'out/probes'/Path(DEFAULTS).name),
                  (MEDIA,P/'out/probes/store-av'/Path(MEDIA).name),(AUDIO,U/'obj/HakiosAudio')):
        check(src.resolve()==src and src.is_file() and files[n]==digest(src),
              'different media build output '+n)
    raw=kernel.read_bytes()
    check(all(v in raw for v in (b'P1media: rear and handset profile=',b'P1input: device=',
          b'P1input: returned session=',b'hakios-mic',b'raphael-camera: rear live-read preview %s; fresh RAW per read')),
          'handset support missing from kernel')
    for n,name,volume,required in (
            (175,'camera-mic','root-camfront',('verified','shared_capture_verified','audio_content_verified','video_verified','dsp_shutdown')),
            (176,'mic-service','root-audio',('ios_capture_verified','two_tone_response_verified','dsp_shutdown'))):
        ref=json.loads((ROOT/f'evidence/p1/{name}-{n}.json').read_text())
        doc=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_text())
        trial=P/f'out/validated/ios-{n}'
        check(ref['trial']==n and all(ref[k] is True for k in required) and
              (ref['run'] if n==175 else ref['coverage']['run'])==doc['run'] and
              doc['manual_return_verified'] and not doc['kernel_panic_in_received_log'] and
              digest(trial/'kernel.macho')==ref['kernel_sha256']==doc['kernel_sha256'] and
              digest(trial/(volume+'.apfs'))==ref['root_sha256']==doc['root_sha256'],
              'unverified handset reference '+str(n))
        if n==176:
            check(ref['source']['adc']==3 and ref['source']['channel']==135 and ref['source']['rate']==48000
                  and [r['reusable'] for r in ref['returned']]==[1,1],'unexpected handset reference route')

LAUNCHD_TIME=r'com\.apple\.xpc\.launchd\|\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{6} '
HALT=re.compile('^'+LAUNCHD_TIME+r'\(system\) <Error>: System shutdown initiated by kernel - launchd got a SIGTERM\r?$',re.M)
HALT_MEDIA=re.compile('^'+LAUNCHD_TIME+r'\(user/501/com\.apple\.mediaserverd \[([1-9]\d*)\]\) <Notice>: '
    r'exited due to SIGKILL( \| sent by launchd\.ios\[1\])? during system shutdown\r?$',re.M)

def _halt_signal_chain(prefix,suffix,pid):
    """When the exit record omits its sender, require launchd's same-PID
    signal, transition and cleanup messages plus its subsequent EXITED event."""
    header='^'+LAUNCHD_TIME+re.escape(f'(user/501/com.apple.mediaserverd [{pid}]) <Notice>: ')
    def exactly_once(text,s):
        pattern=re.compile(header+re.escape(s)+r'\r?$',re.M)
        parts=list(pattern.finditer(text))
        other=suffix if text is prefix else prefix
        return parts[0].start() if len(parts)==1 and not pattern.search(other) else -1
    signal,state,cleanup=[exactly_once(prefix,s) for s in ('signaled service: Killed: 9',
        'service state: SIGKILLed','scheduling cleanup in 3 sec after sending Killed: 9')]
    return (0<=signal<state<cleanup and
            0<=exactly_once(suffix,'service state: exited')<exactly_once(suffix,'internal event: EXITED, code = 0'))

def av_trial_runtime(directory,*,installed=False):
    """Only exempt a launchd-attributed process teardown in the final clean kernel return."""
    final=(directory/'kernel.log').read_bytes().decode('utf8','replace')
    others=[f.read_bytes().decode('utf8','replace') for f in sorted(directory.glob('*.log')) if f.name!='kernel.log']
    term=list(HALT.finditer(final));kills=list(HALT_MEDIA.finditer(final))
    expected=False
    returned=('P1 store: clean shutdown and activation readback=1' in final and
              'P1 auto: embedded kernel and root, read-only local system' in final and
              'P1 store: dedicated HFSX mailbox' in final and 'P1 lab: returned HFSX' not in final
              if installed else 'P1 lab: returned HFSX bytes=' in final)
    if len(term)==len(kills)==1 and term[0].end()<kills[0].start():
        pid=kills[0][1]
        prefix=final[term[0].end():kills[0].start()]
        expected=(f'(user/501/com.apple.mediaserverd [{pid}]) <Notice>: service state: SIGKILLed' in prefix
          and (bool(kills[0][2]) or (installed and _halt_signal_chain(prefix,final[kills[0].end():],pid)))
          and 'loader: persistent stop requests orderly XNU shutdown (sync/unmount enabled)' in final
          and returned and 'kernel returned: log at ' in final
          and '== END OF LOG ==' in final and 'panic(cpu' not in final)
        if expected:
            final=final[:kills[0].start()]+final[kills[0].end():]
    return dict(**av_runtime('\n'.join([*others,final])),launchd_shutdown_termination=expected)

def av_runtime(text):
    """An idle boot can prove registration. It cannot prove a recording."""
    from camera_cycles import MEDIA_CRASH,CAMERA_CRASH
    def values(pattern):
        return sorted(set(int(n) for n in re.findall(pattern,text)))
    return dict(profile=values(r'P1media: rear and handset profile=(\d+)\b'),
        input_device=values(r'P1input: device=(\d+) rate=48000 channels=1 adc=3\b'),
        avc_status=values(r'P1avc: registered status=(-?\d+)\b'),
        mic_opened=values(r'P1input: open session=(\d+)\b'),
        mic_closed=values(r'P1input: close session=(\d+)\b'),
        mic_returned=values(r'P1input: returned session=(\d+) reusable=1\b'),
        mic_fault=bool(re.search(r'P1input: (?:worker unavailable|device=0|returned session=\d+ reusable=0)',text)),
        media_fault=runtime(text)['fault'] or bool(re.search(MEDIA_CRASH+'|'+CAMERA_CRASH,text)) or
            any(s in text for s in ('P1avc: missing ','P1avc: refused missing','P1aclock: refused',
                                     'P1aclock: source fill disabled=0')),
        automatic_actions=any(s in text for s in ('P1race:','p1camui:','P1drain:','P1writer:','P1front: reserved sensor=')),
        recording_verified_by_startup=False)

def av_ready(d):
    return (d['profile']==[1] and d['input_device']==[1] and d['avc_status']==[0] and
            d['mic_opened']==d['mic_closed']==d['mic_returned'] and
            not (d['mic_fault'] or d['media_fault'] or d['automatic_actions']))

def sidebar_runtime(text):
    """One main-queue preparation attempt, deduplicated across USB reads."""
    gates=sorted(set(re.findall(r'p1prepare: home=([01]) recheck=(-?[01])(?=\s|$)',text)))
    if not gates:return None
    attempts=sorted(set(re.findall(r'p1prepare: linked=([01]) still=([01]) us=(\d+) elapsed=(\d+) from=([01]) to=([01])(?=\s|$)',text)))
    skipped='p1prepare: skipped overlay=' in text
    ok=gates==[('1','1')]
    prepared=bool(len(attempts)==1 and attempts[0][:2]==('1','1') and attempts[0][-1]=='0')
    guarded=bool((ok and ((prepared and not skipped) or (not attempts and skipped))) or
                 (gates in ([('0','-1')],[('1','0')]) and not (attempts or skipped)))
    return dict(home_checks=[list(map(int,p)) for p in gates],guarded=guarded,prepared=prepared,
                elapsed_ms=int(attempts[0][3])/1000 if prepared else None)

def runtime(text):
    from camera_cycles import WORKER_FAULT
    # The live reads overlap. Report unique sessions and never add repeated
    # samples or treat a prewarmed sensor as a foreground launch.
    warm=sorted(set(map(int,re.findall(r'raphael-camera: preview warmup=(\d+);',text))))
    starts=sorted(set(map(int,re.findall(r'raphael-camera: session=(\d+) start=1,',text))))
    ends=sorted(set(map(int,re.findall(r'raphael-camera: session=(\d+) end ok=1 stopped=1 cleanup=1 ',text))))
    return dict(warmup=warm,rear_registered='raphael-camera: rear live-read preview registered' in text,
        tuning_loaded="the imx586's colour tuning from /redwood/fw/camera-imx586.isp:" in text,
        sensor_sessions=starts,clean_sessions=ends,
        preview_seen='PrimaryScaler: the first picture given' in text,
        fault=bool(re.search(WORKER_FAULT,text)) or any(s in text for s in ("kernel's camera has had a fault",'focus: completion notification error',
            'focus: stream completion interface unavailable','Raphael frame header rejected:')) or
            bool(re.search(r'raphael-camera: session=\d+ end ok=0',text)))

def validate(tree,tuned=True,store=True):
    def raw(name):
        f=tree/name
        check(f.resolve()==f and f.is_file(),'unsafe camera input '+name)
        return f.read_bytes()
    for name in ('bin/cam-clock','lib/libp1.camera-health.dylib','bin/cam-gesture','bin/ui-drag','bin/av-playback','bin/av-controls','bin/camera-count',
                 'bin/stream-test','bin/net-check','fw/p1-bars-0.mp4','fw/p1-bars-1.mp4','bin/gl-surfaces','lib/p1.original.gl.dylib',
                 'fw/raphael-hall.bin','fw/raphael-camera-front-ready','fw/network','fw/raphael-press.bin',
                 'fw/raphael-oem-lift','bin/cam-decode','bin/cam-files','bin/av-mic','bin/catalog','identityservicesd.app'):
        check(not os.path.lexists(tree/name),'diagnostic or private item in '+tree.name)
    # Verified against all retained production and uninstrumented control trees.
    import hashlib
    av=os.path.lexists(tree/DEFAULTS)
    conf=raw('etc/inject.conf')
    motion=False
    if store:
        import store_motion
        motion=store_motion.selected(tree)
        if motion:
            from motion_inputs import PAIR
            check(av and conf.endswith(PAIR) and conf.count(PAIR)==1,'unexpected Compass scope')
            conf=conf[:-len(PAIR)]
    if av:
        check(store and tuned and conf.endswith(AV_LINE),'unexpected capture defaults')
        conf=conf[:-len(AV_LINE)]
    check(hashlib.sha256(conf).hexdigest()==
          'da01ce713179b76973ee079d4487de88b7f9cc716c6106d7f09e6acc6c93ea7a',
          'unexpected release process bindings')
    jobs='rc-store' if store else 'rc-camcycle'
    expected=(ROOT/'p1/src'/jobs).read_bytes()
    # The first two generations shared a boot volume, prior to device-name.
    if store and not tuned and tree.name=='f250d821268e186b0f140de3ec566da972e66ddb7ad48daaec78249333b8d3cb':
        expected=b'/redwood/bin/hello_dyn K20-P1-store\n/redwood/bin/radio-state &\n'
    if not store and (tree/'bin/guard-open').is_file():
        from camera_cycles import guarded_jobs
        expected=guarded_jobs()
    elif store:
        import store_sense
        if store_sense.selected(tree):
            check(motion and tuned and av,'light requires store motion and AV')
            expected=store_sense.jobs(True)
        check(not os.path.lexists(tree/'bin/guard-open'),'test-only UI guard in production')
    check(raw('etc/rc.jobs')==expected,'unexpected startup jobs')
    media,sb=raw(MEDIA),raw(SB)
    if (tree/'lib/libhakios.gl.dylib').exists():
        check(b'P1plane:' not in raw('lib/libhakios.gl.dylib'),'planar observer in release')
    check(not any(x in media or x in sb for x in DIAG),'diagnostic instrumentation found')
    check(raw(REAR)==b'rear-only\n' and raw(TABLE) and
          digest(tree/TABLE)=='51853fd2786133e689fd5f2c2d3da443ae70af915541f938bb7b45182b6dcae8',
          'unexpected rear camera input')
    files=[MEDIA,SB,TABLE,REAR]
    check(av==(b'P1avc: registered status=' in media) and av==os.path.lexists(tree/LICENSE),
          'partial AVC installation')
    if av:
        defaults=raw(DEFAULTS)
        check(all(v in defaults for v in (b'CAMUserPreferenceCaptureEncodingBehavior',b'com.apple.camera',b'p1_av=2',
              b'var_hfs=ufs_darwin_data',b'p1_slim=10')) and not any(v in defaults for v in
              (b'P1race:',b'p1flip:',b'cam-decode',b'simulateImageWellTap',b'P1writer:')),
              'unexpected capture preferences')
        check(raw(LICENSE)==(ROOT/'p1/licenses/OpenH264-2.7.0.txt').read_bytes() and
              b'/dev/hakios-mic' in raw(AUDIO) and
              all(v in media for v in (b'P1aclock: source fill disabled=',b'p1_av=2',b'p1_slim=10',
                  b'var_hfs=ufs_darwin_data',b'Raphael 1080p preview:',b'Raphael preview SIMD:')) and
              not any(v in media for v in (b'P1writer:',b'P1drain:',b'P1race:',b'P1meter:',b'P1front: reserved sensor=')),
              'invalid AVC, microphone or release instrumentation')
        files.extend(AV_FILES)
    if tuned:
        import camera_tuning
        check(raw(ISP)==camera_tuning.build()[0],'wrong IMX586 calibration')
        check(all(x in media for x in (b'kFigCaptureStreamNotification_AFOperationCompleted',
              b'CMNotificationCenterPostNotification',b'Raphael callback gaps:')),
              'incomplete camera bridge')
        files.append(ISP)
    verified={n:digest(tree/n) for n in files}
    if motion:verified.update(store_motion.validate(tree))
    return verified

def archive_preview(image,jobs_data=None):
    """Keep the assembled preview tree, keyed by a verified APFS replay."""
    from store_root import U,POOL,matches_image
    check(POOL.resolve()==POOL and POOL.is_dir() and POOL.stat().st_uid==os.getuid()
          and not POOL.stat().st_mode&0o077,'unsafe input pool')
    if jobs_data is None:jobs_data=(ROOT/'p1/src/rc-camcycle').read_bytes()
    dst=POOL/digest(image)
    if not dst.exists():
        check(not dst.is_symlink(),'unsafe preview archive')
        check(image.name in ('root-camcycle.apfs','root-camgesture.apfs','root-camwatch.apfs','root-audio.apfs'),
              'unexpected preview volume')
        for src in [U/image.stem,*sorted(U.glob('.prior-diag.*/root'))]:
            jobs=src/'etc/rc.jobs'
            if not jobs.is_file() or jobs.read_bytes()!=jobs_data:continue
            if not matches_image(src,image):continue
            with tempfile.TemporaryDirectory(dir=POOL,prefix='.preview-') as tmp:
                out=Path(tmp)/'tree'
                subprocess.run(['/bin/cp','-a',src,out],check=True)
                check(matches_image(out,image) and not dst.exists(),'copied preview differs')
                out.rename(dst)
            break
    check(dst.is_dir() and (dst/'etc/rc.jobs').read_bytes()==jobs_data and matches_image(dst,image),'missing matching preview tree')
    return dst

def audit(n,package=None):
    import camera_cycles
    from store_root import U,matches_image
    check(1<=n<=999,'invalid trial')
    trial=P/f'out/validated/ios-{n}'
    doc=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    jobs=(trial/'trial-args').read_text().splitlines()
    check(jobs[0]=='camcycle' and jobs[-2:]==['--rear-warmup','4'] and
          doc['returned_store']['installed_slot_verified'] and doc['manual_return_verified'] and
          not (doc['kernel_panic_in_received_log'] or doc['timer_configured']),'unverified camera trial')
    cycles=camera_cycles.evidence(PRIVATE/'runs'/doc['run'])
    check(cycles==doc['camera_cycles'] and cycles['all_cycles_verified'] and cycles['tuned_each_cycle']
          and cycles['auxiliary_sessions_closed'] and cycles['gap_statistics_complete']
          and not cycles['saved_framebuffers'],'incomplete preview regression')
    original=trial/'root-camcycle.apfs'
    if package:
        import store_package as pkg
        from store_root import tree_for
        base,meta=pkg.verify(package,False)
        check(pkg.camera_options(meta)==dict(rear_warmup=4),'package lacks this preview profile')
        store=base/'root-store.apfs'
        kernel=base/'kernel.macho'
        production=tree_for(meta)
    else:
        store=verified('root-store')
        kernel=S/'build/artifacts/kernel.macho'
        production=U/'root-store'
    check(digest(original)==doc['root_sha256'] and
          digest(kernel)==digest(trial/'kernel.macho')==doc['kernel_sha256'],
          'camera run used different binaries')
    guard='--guard-ui' in jobs
    if guard:
        text=b'\n'.join(f.read_bytes() for f in (PRIVATE/'runs'/doc['run']).glob('live-*.log'))
        check(b'p1ui-owner: guarded RAM input ready' in text and b'p1ui-owner: physical input' not in text and
              b'p1ui-owner: skipped' not in text,'scripted preview lost input ownership')
    ref=archive_preview(original,camera_cycles.guarded_jobs() if guard else None) if package else U/'root-camcycle'
    check(matches_image(ref,original) and matches_image(production,store),'boot tree replay mismatch')
    inputs=validate(production)
    check(validate(ref,store=False)==inputs,'production camera differs from preview test')
    if guard:
        for k in ['lib/libhakios.gl.dylib','bin/radio-state']:
            check(digest(production/k)==digest(ref/k),'different runtime '+k)
            inputs[k]=digest(ref/k)
    sidebar=b'p1prepare: linked=' in (production/SB).read_bytes()
    if sidebar:check(b'p1prepare: home=1 recheck=' in (production/SB).read_bytes(),'unconditional sidebar preparation')
    facts=dict(trial=n,run=doc['run'],kernel_sha256=doc['kernel_sha256'],store_sha256=digest(store),
        sidebar_preparation=sidebar,
        preview_sha256=doc['root_sha256'],matched_components=inputs,byte_identical_trees_repacked=True,
        preview_cycles=len(cycles['cycles']),diagnostic_hooks=False,automatic_camera_launch=False,
        rear_only=True,rear_warmup=4)
    if b'Raphael 1080p preview:' in (production/MEDIA).read_bytes():
        check(guard and b'Raphael preview SIMD:' in (production/MEDIA).read_bytes(),'1080p needs guarded preview evidence')
        facts['video_neon']=True
    result=ROOT/f'evidence/p1/store-camera-{n}.json'
    if package:
        saved=json.loads(result.read_bytes())
        saved.setdefault('sidebar_preparation',False)
        check(saved==facts,'archived package differs from release input')
    else:write_json(result,facts)
    print('verified preview and production components',n,inputs[MEDIA],facts['store_sha256'])
    return facts

if __name__=='__main__':
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('cycle',type=int)
    p.add_argument('--archive-package',help='replay a matched historical package, preserving the preview tree')
    a=p.parse_args()
    audit(a.cycle,a.archive_package)
