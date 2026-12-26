"""Offline verification of audio and two silent, local AVC charts on Raphael."""
import argparse,hashlib,json,os,re,subprocess
from pathlib import Path
from snapshot import ROOT,PRIVATE,check
from store_camera import archive_preview
from pack_ram import P,unpack_xnup
from ios_images import digest
from store_recovery import write_json
from stream_fixture import SIZES,FRAMES,inspect
from field_link import continuous,reads

AV_BEGIN='P1av: begin AVC 420v charts=2'
AV_END='P1av: done completed=2'
ACCOUNT='P1gl: frame=16 live=0 peak=2 capacity=64 created=32 rebound=0 deleted=32 failed=0'
PLANE=re.compile(r'^P1plane: frame=(\d+) pf=([a-f0-9]{8}) p=([01]) wh=(\d+)x(\d+) pitch=(\d+) offset=(\d+) seed=(\d+) n=(\d+) zero=(\d+)/(\d+) empty=(\d+)$',re.M)
AUDIO=re.compile(r'^sound: raphael media ios=(\d+) fed=(\d+) peak=(\d+) back=(\d+) errors=(\d+) underflows=(\d+) on=([01]) fault=([01])$',re.M)
VOLUME=re.compile(r'^sound: raphael iOS volume generation=(\d+) mute=([01]) extra=(\d+) software_gain_Q30=(\d+)$',re.M)
PINS=re.compile(r'^sound: QUAT SD0 media data: (\d+) changes and (\d+) ones in (\d+) reads \((\d+) us\)$',re.M)
SHA=('da8e4d7fcd4710aee427ce2b323809ea22af51ebad31241ebd5ae0716313a21c',
     '2ead8657629262982fe08098ded8530a9021fa0390838c74bec1ebc42732542e')

def charts(t):
    """Verify each individual per-frame comparison, including its context."""
    check(t.count(AV_BEGIN)==t.count(AV_END)==t.count(ACCOUNT)==1,'no unique probe lifetime')
    begin=t.index(AV_BEGIN);end=t.index(AV_END)
    check(begin<t.index(ACCOUNT)<end and not any(m in t[begin:end] for m in
        ('A SHADER DOES NOT COMPILE','P1gl: allocation failed','GPU is not done','panic(cpu')),'GPU error during charts')
    rows=[m[0] for m in re.finditer(r'^P1av: [^\n]+$',t,re.M)]
    expected=[AV_BEGIN,'P1av: renderer=FD640 units=2 offscreen=8x3']
    planes=[m for m in PLANE.finditer(t,begin,end) if int(m[1])<16 and m[2]=='34323076']
    check(len(planes)==32,'lost test plane uploads')
    out=[]
    for i,(w,h) in enumerate(SIZES):
        pitch=(640,896)[i]
        chroma=(235584,430144)[i] # First decoder pads its luma plane to 368 lines.
        expected.append(f'P1av: clip={i} cv={w}x{h} pf=34323076 planes=2 surface=1')
        for j in range(2):
            expected.append(f'P1av: clip={i} plane={j} stride={pitch} pitch={pitch} same=1 io={w>>j}x{h>>j}')
        for n in range(FRAMES):
            frame=i*FRAMES+n
            line=f'P1av: clip={i} n={n} cv=0/0/0 io=0/0/0 gl=0/0/0 diff=0/0/0 err=0'
            expected.append(line)
            for j in range(2):
                m=planes[frame*2+j]
                check((int(m[1]),*map(int,m.groups()[2:7]),*map(int,m.groups()[8:]))==
                       (frame,j,w>>j,h>>j,pitch,(64,chroma)[j],frame+1,0,0,0)
                       and m.start()<t.find(line)<t.index(ACCOUNT),'different test plane, offset or order')
            check(planes[frame*2][8]==planes[frame*2+1][8],'seed changed between planes')
        expected.append(f'P1av: end clip={i} count=8 completed=1 error=0')
        out.append(dict(width=w,height=h,frames=FRAMES,pitch=pitch,plane_offsets=[64,chroma]))
    expected.append(AV_END)
    check(rows==expected and t.count('P1av:')==len(expected),'failed, repeated or incomplete chart comparisons')
    return dict(clips=out,renderer='FD640',format='420v',offscreen=True,positions_per_frame=24,
        channels=['Y','Cb','Cr'],comparisons_per_stage=len(SIZES)*FRAMES*24*3,
        max_allowed_delta=dict(cv_reference=4,cv_surface=0,gl_reference=4,gl_cv=1),
        outside_tolerance=0,textures_created_and_deleted=32,
        excluded_from_validation=['window composition','web video playback','screen scanout'])

LAUNCHD_PREFIX=re.compile(r'com\.apple\.xpc\.launchd\|\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{6} \(pid/\d+ \[[A-Za-z0-9_.-]+\]\) <Notice>: Service stub created for com\.apple\.[A-Za-z0-9_.-]+')

def audio_counters(t):
    # Keep the raw USB byte stream intact. Accept an embedded counter only
    # as a complete, contiguous suffix, with the interrupted launchd notice
    # independently accounted for on both sides of that record.
    rows=[];embedded=0
    for m in re.finditer(r'(?m)^[^\n]*sound: raphael media ios=[^\n]*$',t):
        row=m[0];pos=row.index('sound: raphael media ios=')
        if pos:
            end=t.find('\n',m.end()+1)
            check(end>m.end()+1 and LAUNCHD_PREFIX.fullmatch(row[:pos]+t[m.end()+1:end]),
                  'unattributed prefix on media counter')
            embedded+=1
        exact=AUDIO.fullmatch(row[pos:])
        check(exact,'fragmentary media counter')
        rows.append(tuple(map(int,exact.groups())))
    check(rows and len(rows)==t.count('sound: raphael media ios='),'incomplete media counters')
    return rows,embedded

def audio(t):
    prompts=re.findall(r'^K20/P1 playback .+$',t,re.M)
    check(len(prompts)==t.count('K20/P1 playback ')==3,'missing or repeated sound probe')
    start=re.fullmatch(r'K20/P1 playback category=1 active=1 speaker=1 volume_milli=(\d+) err=0',prompts[0])
    progress=re.fullmatch(r'K20/P1 playback prepared=1 started=1 duration_ms=1200 progressed_ms=(\d+) advances=(\d+) err=0',prompts[1])
    check(start and 0<int(start[1])<=1000 and progress and 1000<=int(progress[1])<=1200 and
          int(progress[2])>0 and prompts[2]=='K20/P1 playback closed=1 rc=0','no speaker playback progress')
    def series(rx,marker):
        rows=[tuple(map(int,m.groups())) for m in rx.finditer(t)]
        check(rows and len(rows)==t.count(marker),'missing or interleaved '+marker)
        return rows
    rows,embedded=audio_counters(t)
    vol=series(VOLUME,'sound: raphael iOS volume generation=')
    pins=series(PINS,'sound: QUAT SD0 media data:')
    starts=t.count('sound: raphael media amplifier started; physical sound unconfirmed')
    check(starts==len(pins) and any(0<x<=total and 0<ones<=total for x,ones,total,us in pins)
          and any(x[1]>0 and x[2]>0 for x in rows),'no real media activity')
    check(all(x[1]<=x[0] and x[2]<=32768 for x in rows) and
          all(all(a[j]<=b[j] for j in (0,1,3,4,5)) for a,b in zip(rows,rows[1:])),'inconsistent sound counters')
    return dict(probe=dict(volume_milli=int(start[1]),duration_ms=1200,progressed_ms=int(progress[1]),
        advances=int(progress[2]),speaker_route=True),samples=len(rows),embedded_media_rows=embedded,amp_starts=starts,
        volume_generation_mute_extra_gainQ30=vol,pin_windows_with_changes=sum(x[0]>0 for x in pins),
        media_last=dict(zip('ios_frames fed_frames peak returned_periods errors underflows amplifier_on fault'.split(),rows[-1])),
        max_peak=max(x[2] for x in rows),observed_fault=any(x[-1] for x in rows) or 'amplifier start failed' in t,
        scope='Aggregate counters include startup and interactive audio. Pin transitions do not verify acoustic output.')

def audio_tree(img):
    """Use the verified image to select a tree, independent of trial number."""
    from store_root import U,POOL
    base=(ROOT/'p1/src/rc-audio').read_bytes()+b'/redwood/bin/stream-test &\n'
    net=b'/redwood/bin/net-check &\n'
    import radio_pages
    retained=POOL/digest(img)
    trees=[retained] if retained.exists() else [U/img.stem,*sorted(U.glob('.prior-diag.*/root'))]
    for tree in trees:
        action=tree/'etc/rc.jobs'
        if not action.is_file():continue
        jobs=action.read_bytes()
        if jobs not in (base,base+net,radio_pages.jobs()):continue
        if tree!=retained:
            from store_root import matches_image
            if not matches_image(tree,img):continue
        saved=archive_preview(img,jobs)
        check((saved/'bin/net-check').is_file()==(jobs!=base) and
              (saved/'bin/radio-open').is_file()==(jobs==radio_pages.jobs()),'inconsistent connection probe')
        return saved
    raise RuntimeError('no matching verified audio tree')

def inputs(n,run,doc):
    trial=P/f'out/validated/ios-{n}';img=trial/'root-audio.apfs'
    v=json.loads((trial/'root-audio.verified.json').read_bytes())
    check(digest(img)==doc['root_sha256']==v['sha256'] and v['image']==img.name and
          v['apfsck']=='clean' and v['differences']==0 and v['bytes']==img.stat().st_size and v['xnu_census']>=516,
          'APFS verification not bound to trial')
    x=unpack_xnup((run/'ios.xnup').read_bytes())
    args=x['cmdline'].rstrip(b'\0').split()
    check(x['ramdisk']==img.read_bytes() and x['kernel']==(trial/'kernel.macho').read_bytes() and
          hashlib.sha256(x['kernel']).hexdigest()==doc['kernel_sha256'] and
          all(args.count(k)==1 for k in [b'adsp=1',b'sound=4',b'sound_below=240',b'sound_gain=0',
                                         b'wifi_loud=1',b'ufs_write=0']) and
          len(args)==len({f.split(b'=')[0] for f in args}),'different playback policy or XNUP')
    tree=audio_tree(img)
    hashes={name:digest(tree/name) for name in ['bin/stream-test','bin/av-playback','lib/libhakios.gl.dylib',
        'lib/libOSMesa.8.dylib','lib/libhakios.media.dylib','lib/HakiosAudio.driver/HakiosAudio','etc/rc.jobs']}
    if (tree/'bin/net-check').exists():hashes['bin/net-check']=digest(tree/'bin/net-check')
    if (tree/'bin/radio-open').is_file():
        check(b'p1_join=1' in args and b'p1_ui_guard=1' in args and b'touch_lat=1' in args,
              'missing RAM input protection')
        hashes['bin/radio-open']=digest(tree/'bin/radio-open')
    check(b'P1plane:' in (tree/'lib/libhakios.gl.dylib').read_bytes(),'no video telemetry')
    ref=[]
    for i,(w,h) in enumerate(SIZES):
        f=tree/f'fw/p1-bars-{i}.mp4'
        check(digest(f)==SHA[i],'unexpected test video')
        raw=subprocess.check_output(['ffmpeg','-nostdin','-v','error','-i',f,'-an','-pix_fmt','yuv420p',
                                     '-f','rawvideo','-fps_mode','passthrough','-'])
        ref.append(dict(sha256=SHA[i],max_host_delta=inspect(raw,w,h)))
    return dict(components=hashes,repacked_apfs_identical=True,apfs_items=v['xnu_census'],host_decodes=ref)

def runtime(t):
    check(t.count('P1plane:')==len(list(PLANE.finditer(t))),'ambiguous sampled uploads')
    matches=[m for m in PLANE.finditer(t) if m.start()>t.index(AV_END)]
    by_size={}
    for m in matches:
        f,p,w,h,step,n,zero0,zero1,empty=map(int,(m[1],m[3],m[4],m[5],m[6],m[9],m[10],m[11],m[12]))
        check(w*h>0 and step>=w*(p+1) and max(zero0,zero1)<=192 and empty<=n,'invalid planar statistics')
        key=f'{m[2]}-p{p}-{w}x{h}'
        row=by_size.setdefault(key,dict(upload_samples=0,first_frame=f,last_frame=f,observed_all_zero=0))
        row['upload_samples']+=1
        row['last_frame']=f
        row['observed_all_zero']+=int(192 in (zero0,zero1))
    return dict(dimensions=by_size,scope='After the chart process exited. Sampled uploads only, 192 positions per plane. No pixel content retained.')

def mono_report(live,final,fed):
    marker='P1mono: TFA9874 slot=0 pre_guard_mix=1/2+1/2'
    rows=re.findall(r'^P1mono: frames=(\d+) distinct_in=(\d+) unequal_out=(\d+) protected_peak=(\d+) below=(\d+)$',final,re.M)
    check(live.count(marker)==1 and len(rows)==1,'incomplete speaker fold record')
    frames,distinct,different,peak,below=map(int,rows[0])
    check(frames==fed>0 and 0<=distinct<=frames and different==0 and peak<=4096 and below==240,
        'unexpected frame count, channel output, headroom or attenuation')
    return dict(slot=0,frames=frames,distinct_input_pairs=distinct,unequal_output_pairs=different,
        protected_peak=peak,attenuation_eighths_db=below,acoustic_measurement=False)

def inactive_pin_record(n,d,run,t,coverage):
    """Keep independent chart and feeder results when the pin test fails."""
    windows=[list(map(int,m.groups())) for m in PINS.finditer(t)]
    check(windows and len(windows)==t.count('sound: QUAT SD0 media data:') and
          all(x==ones==0 and total>0 and us>0 for x,ones,total,us in windows),
          'unknown or partial pin sample')
    rows,embedded=audio_counters(t)
    f=d['audio']['feeder']
    check(coverage['entire_live_history'] and f['ios_frames']==f['fed_frames']>0 and
          f['fed_frames']>=rows[-1][1] and not any(f[k] for k in ('failed','errors','underflows')),
          'inconsistent final playback counters')
    record=dict(trial=n,run=d['run'],kernel_sha256=d['kernel_sha256'],root_sha256=d['root_sha256'],
        coverage=coverage,**inputs(n,run,d),test_charts=charts(t),final_feeder=f,
        samples=len(rows),embedded_media_rows=embedded,peak=max(v[2] for v in rows),
        pin_changes_ones_reads_us=windows,physical_pin_activity_verified=False,passed=False,
        scope='No transition in the observed window. No inference about audio outside it or audible sound.')
    write_json(ROOT/f'evidence/p1/stream-incomplete-{n}.json',record)

def report(n):
    d=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    run=PRIVATE/'runs'/d['run'];obs=PRIVATE/'observations'/str(n)
    check(d['manual_return_verified'] and d['returned_store']['installed_slot_verified'] and
          d['springboard_finished'] and d['coreanimation_fd640'] and not d['kernel_panic_in_received_log'] and
          d['installed_source']['data']=='ram' and (run/'audio-probe').read_text().strip()=='1 4','incomplete audio boot')
    files=reads(obs/'log',run)
    check(files and all(f.samefile(obs/'log'/f.name) for f in run.glob('live-*.log')),'incomplete local capture')
    t,coverage=continuous(files)
    try:observed=audio(t)
    except RuntimeError as exc:
        if str(exc)=='no real media activity':inactive_pin_record(n,d,run,t,coverage)
        raise
    av=charts(t);final=d['audio'];f=final['feeder']
    check(all(final[k] for k in ['media_sink','sound_cleanup','amp_started','watcher_stopped','amp_powered_down',
          'shutdown','board_readback','engagement_and_clock']) and f['ios_frames']==f['fed_frames']>0 and
          f['ios_frames']>=observed['media_last']['ios_frames'] and not any(f[k] for k in
          ('failed','errors','underflows')) and not final['amp_fault'] and not observed['observed_fault'],
          'incomplete DSP drain or amplifier fault')
    seen=runtime(t)
    result=dict(trial=n,run=d['run'],root_sha256=d['root_sha256'],kernel_sha256=d['kernel_sha256'],
        coverage=coverage,**inputs(n,run,d),test_charts=av,interactive=seen,audio=observed,final_feeder=f,
        amp_powered_down=True,volume_policy=dict(attenuation_eighths_db=240,preamp_db=0))
    if b'P1mono: TFA9874' in (P/f'out/validated/ios-{n}/kernel.macho').read_bytes():
        final_log=(run/'kernel.log').read_text(errors='replace')
        result['speaker_fold']=mono_report(t,final_log,f['fed_frames'])
    if n==120:
        check(all(k in seen['dimensions'] for k in ('34323076-p0-1280x720','34323076-p1-640x360')) and
              'hakios: audio: stopped after 18.26 s (0 frames not taken by /dev/hakios-audio)' in t,
              'no matching interactive movie window')
        result['user_report']=dict(after_wifi_reconnect=True,video_looked_normal=True,external_speaker_audible=True,
            quiet=True,thin_sound=True,acoustic_measurement=False,other_videos_untested=True)
    write_json(ROOT/f'evidence/p1/stream-device-{n}.json',result)
    print('trial',n,'charts',av['comparisons_per_stage'],'final PCM',f['fed_frames'],'firmware faults',final['amp_fault'])
    return result

if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('trial',type=int)
    report(ap.parse_args().trial)
