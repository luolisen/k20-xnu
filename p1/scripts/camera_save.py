"""Measure RAM Camera.app shutter/stop -> well -> DCIM. No file names or payloads.
An observation is an upper bound with polling latency. An indexed movie is
distinct from a successfully decoded stream or a verified microphone.
"""
import argparse,json,re,hashlib,statistics
import camera_trap as trap,camera_cycles as cam,front_interactive as front
from snapshot import ROOT,PRIVATE,check
from pack_ram import unpack_xnup
from store_recovery import write_json

FILES=re.compile(r'^P1files: us=(\d+) dirs=(\d+) photo=(\d+)/(\d+) movie=(\d+)/(\d+) video=(\d+) audio=(\d+) frames=(\d+) ms=(\d+) zero=(\d+) errors=(\d+) unavailable=(\d+)$',re.M)
FORMATS=re.compile(r'^P1formats: us=(\d+) jpg=(\d+) heic=(\d+) avc=(\d+) hevc=(\d+) matrix=(\d+) reflected=(\d+)$',re.M)
BOXES=re.compile(r'^P1boxes: us=(\d+) parsed=(\d+) ftyp=(\d+) moov=(\d+) mdat=(\d+) changed=(\d+)$',re.M)
TRACKS=re.compile(r'^P1tracks: us=(\d+) vide=(\d+)/(\d+) soun=(\d+)/(\d+) duration=(\d+)/(\d+)$',re.M)
GRAPH=re.compile(r'^P1graph: us=(\d+) mode=(\d+) mirror=([01]) photo=(\d+) video=(\d+) front=(\d+) back=(\d+) shown=(\d+)$',re.M)
STATE=re.compile(r'^P1save: us=(\d+) mode=(-?\d+) recording=([01]) well=([01]) front=(\d+) shown=(\d+)$',re.M)
METER=re.compile(r'^hakios: camera: P1meter: seq=(\d+) mean=([\d.]+) green=([\d.]+) peak=([\d.]+) clip=(\d+)/(\d+) neutral=(\d+) wb=([\d.]+)/([\d.]+) digital=([\d.]+) lines=(\d+) gain=(\d+)$',re.M)
def rows(text,pattern,keys):
    return [dict(zip(keys.split(),map(int,m.groups()),strict=True)) for m in pattern.finditer(text)]
def parse(t):
    # This specific platform message lacks its trailing newline. Split only
    # before an intact file snapshot. All four records must share the same
    # timestamp and remain strictly ordered. Never repair partial fields.
    t=re.sub(r'^FindLocalMacAddress did not find bootargs for random address generation(?=P1files: us=)',
             lambda m:m[0]+'\n',t,flags=re.M)
    files=rows(t,FILES,'us dirs photos photo_bytes movies movie_bytes video audio frames duration_ms zero errors unavailable')
    formats=rows(t,FORMATS,'us jpg heic avc hevc matrix reflected')
    boxes=rows(t,BOXES,'us parsed ftyp moov mdat changed')
    tracks=rows(t,TRACKS,'us video video_samples audio audio_samples duration scale')
    state=rows(t,STATE,'us mode recording well front shown')
    graph=rows(t,GRAPH,'us mode mirror photo video front back shown')
    meter=[v for v in METER.findall(t) if float(v[3]) and int(v[5])==78732 and int(v[4])<=int(v[5])]
    valid=bool(files and len(files)==t.count('P1files:') and all(
        not (f['errors'] or f['unavailable']) and f['audio']<=f['video']<=f['movies'] and
        f['zero']<=f['movies']+f['photos'] and (not f['video'] or min(f['frames'],f['duration_ms'],f['movie_bytes'])>0)
        for f in files) and all(a['us']<b['us'] for a,b in zip(files,files[1:])))
    if formats or 'P1formats:' in t:
        valid &= len(formats)==len(files)==t.count('P1formats:') and all(
            v['us']==f['us'] and v['jpg']+v['heic']==f['photos'] and v['hevc']+v['avc']<=f['video'] and
            v['reflected']<=v['matrix']<=f['video'] for v,f in zip(formats,files))
    if boxes or 'P1boxes:' in t:
        valid &= len(boxes)==len(files)==t.count('P1boxes:') and all(
            b['us']==f['us'] and all(f['video']<=b[k]<=f['movies']-b['changed']
                for k in ('parsed','ftyp','moov','mdat')) for b,f in zip(boxes,files))
    if tracks or 'P1tracks:' in t:
        valid &= len(tracks)==len(files)==len(boxes)==t.count('P1tracks:') and all(
            x['us']==f['us'] and f['video']<=x['video']<=b['moov'] and f['audio']<=x['audio']<=b['moov'] and
            f['frames']<=x['video_samples'] and (x['video'] or not x['video_samples']) and
            (x['audio'] or not x['audio_samples']) and (f['movies']==1 or not (x['duration'] or x['scale']))
            for x,f,b in zip(tracks,files,boxes))
    visible_graphs=[v for v in graph if v['shown']==1 and v['front']+v['back']==1]
    graph_valid=bool(visible_graphs and len(graph)==t.count('P1graph:') and
        all(a['us']<b['us'] for a,b in zip(graph,graph[1:])) and
        all(v['front']==v['mirror'] for v in visible_graphs))
    actions=[dict(action=m[1],us=int(m[2]),sent=int(m[3])) for m in re.finditer(
        r'^P1race: (shutter|start|stop) us=(\d+) sent=([01])$',t,re.M)]
    well=[(int(a),int(b)) for a,b in re.findall(r'^P1race: well us=(\d+) delay=(\d+)$',t,re.M)]
    marks=[x for x in actions if x['sent'] and x['action'] in ('shutter','stop')]
    times={}
    if len(marks)==1:
        a=marks[0]['us'];photo=marks[0]['action']=='shutter'
        def delta(us):return round((us-a)/1000,3)
        onset=a if photo else actions[0]['us']
        single=photo or (len(actions)==2 and actions[0]['action']=='start' and actions[0]['sent'] and onset<a)
        first=next((f for f in files if f['us']>onset and
            (f['photo_bytes'] and f['photos'] if photo else f['movie_bytes'] and f['movies'])),None)
        before=[f for f in files if f['us']<onset]
        observed=bool(valid and single and before and not (before[-1]['photos'] or before[-1]['movies']) and first and
            all((v['photos']<=1 and not v['movies'] if photo else v['movies']<=1 and not v['photos'])
                for v in files if v['us']>=onset))
        if len(well)==1 and well[0][0]-a==well[0][1]>0:
            times.update(well_ms=delta(well[0][0]),viewfinder_absent_after_tap=any(
                v['mode']==-1 and not v['shown'] and v['us']>well[0][0] for v in state))
        if observed:
            key='photo_bytes' if photo else 'movie_bytes'
            repeats=[f for f in files if f['us']>=first['us']]
            times.update(dcim_first_ms=delta(first['us']),bytes_at_first=first[key],
                stable_for_ms=round((repeats[-1]['us']-first['us'])/1000,3) if all(
                    all(f[k]==first[k] for k in (key,'video','audio','movies','photos','frames','duration_ms')) and
                    not f['zero'] for f in repeats) else None)
            if not photo:
                ready=next((f for f in repeats if f['video']==1),None)
                times['indexed_ms']=delta(ready['us']) if ready else None
        if not photo and len(actions)==2 and actions[0]['action']=='start' and actions[0]['sent']:
            times.update(start_to_stop_ms=round((a-actions[0]['us'])/1000,3),recording_observed=any(
                v['recording'] and v['mode']==1 and actions[0]['us']<=v['us']<=a for v in state))
    crashes={k:len(re.findall(r,t)) for k,r in [('media',cam.MEDIA_CRASH),('camera',cam.CAMERA_CRASH),
        ('traps',r'(?m)^P1mediaTrap:'),('empty_metadata',r'Could not write 0 length JPG to /var/mobile/Media/PhotoData/Metadata/')]}
    movie=None
    if valid and formats and len(marks)==1 and marks[0]['action']=='stop' and 'dcim_first_ms' in times:
        final=files[-1];enc=formats[-1]
        movie=dict(indexed_single_movie=bool(final['movies']==final['video']==1 and
                   not final['zero'] and final['duration_ms'] and final['frames']),
                   recording_confirmed=bool(times.get('recording_observed')),audio_samples=bool(final['audio']),
                   format='avc' if enc['avc']==1 else 'hevc' if enc['hevc']==1 else None,
                   reflected=bool(enc['reflected']) if enc['matrix']==1 else None,
                   mean_fps=round(final['frames']*1000/final['duration_ms'],3) if final['duration_ms'] and final['video']==1 else None)
    return dict(files_valid=bool(valid),file_snapshots=files,formats=formats,boxes=boxes,tracks=tracks,graph=graph,actions=actions,
        visible_graphs_match_mirror=graph_valid,visible_graph_count=len(visible_graphs),movie=movie,
        camera_user_input='p1ui-owner: physical input' in t,observed_timing=times,incidents=crashes,
        mirror_preference_set='p1mirror: initial=1 preference=1' in t,
        preview_mirrored=bool(re.search(r'p1mirror: us=\d+ front=1 back=0 reflected=1 saved_pref=1',t)),
        front_meter=dict(samples=len(meter),median_clip_pct=round(statistics.median(100*int(v[4])/int(v[5]) for v in meter),4) if meter else None),
        still_render_ms=[float(v) for v in re.findall(r'Raphael delivery enter: frame=\d+ output=StillImage graph=1 pool=[\d.]+ ms render=([\d.]+) ms',t)],
        still_encode_ms=[int(v) for v in re.findall(r'hakios: mediaserverd: a photograph of \d+x\d+ encoded in (\d+) ms',t)],
        ended='p1camui: end ' in t and 'argv[1] = K20-P1-front-complete' in t,
        abi_refused='refused ABI' in t)
def with_traps(obs,report):
    # With gaps a final kernel event cannot be attributed to any individual
    # USB interval. Keep those intervals live-only and count the run separately.
    check(len(obs)==len(report['spans']) and sum(v['incidents']['traps'] for v in obs)==report['live_count'],
        'trap/log mismatch')
    summary=dict(live=report['live_count'],final=report['final_count'],unique=len(report['traps']),
                 kernel_log_sha256=report['kernel_log_sha256'])
    for v in obs:
        inc=v['incidents']
        inc['live_traps']=inc['traps']
        if len(obs)==1:inc['traps']=summary['unique']
    return summary
def collect(n):
    verified=front.collect(n);run=verified['run'];d=PRIVATE/'runs'/run
    data=unpack_xnup((d/'ios.xnup').read_bytes())
    check(b'p1_camdiag=1' in data['cmdline'].rstrip(b'\0').split() and b'P1mediaTrap:' in data['kernel'],'missing traces')
    spans=trap.read(run)
    check(verified['span_sha256']==[hashlib.sha256(b).hexdigest() for b in spans],'different log ranges')
    result=dict(trial=n,run=run,kernel_sha256=verified['kernel_sha256'],root_sha256=verified['root_sha256'],
        span_sha256=verified['span_sha256'],mechanical_pairs=verified['complete_mechanical_pairs'],
        continuous=len(spans)==1,observations=[parse(v.decode(errors='replace').replace('\r','')) for v in spans],
        limits=['Temporary DCIM directory sampled every 250 ms. Timing includes poll latency. No Photos DB or persistent writes verified.',
                'Photo size and extension do not establish decodability. Movie container duration and sample tables do not establish playback or microphone activity.',
                'Preview mirror and capture graph flags do not validate physical output orientation.'])
    report=trap.report(run)
    check(report['spans']==result['span_sha256'],'trap sources changed')
    result['trap_summary']=with_traps(result['observations'],report)
    write_json(ROOT/f'evidence/p1/camera-save-{n}.json',result)
    return result
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('n',type=int)
    for v in collect(ap.parse_args().n)['observations']:
        print('timeline',v['observed_timing'],'files',v['files_valid'],v['file_snapshots'][-1:] or None,
              'incidents',v['incidents'],'meter',v['front_meter'],'encoding',v['still_encode_ms'])
