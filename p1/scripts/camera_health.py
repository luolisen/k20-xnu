"""Match Camera foreground lifetimes with main-queue and AVFoundation counters.
Only lifecycle summaries are exported. This observes state, never layer contents.
"""
import argparse,json,re
from pathlib import Path
from snapshot import ROOT,PRIVATE,check
from pack_ram import P
from ios_images import digest
from store_recovery import write_json
from camera_cycles import sequences,timed_jobs,CONTROL,TIMED
import camera_liveness as live
FIELDS='pid id us elapsed ticks max late stalls probes running visible presented first missed gap capped cost'.split()
ROW=re.compile(r'p1camui: (installed|begin|tick|ready|end)'+''.join(' '+k+r'=(\d+)' for k in FIELDS)+r'(?=\s|$)')
CUMULATIVE='elapsed ticks max late stalls probes running visible presented first missed gap capped cost'.split()

AF_INTERRUPTION=re.compile(r'^(p1camui: ready [^\n]{1,150} late=\d+)'
    r'raphael-af: session=(\d+) move target=(\d+) actual=(\d+) success=1 effective-frame=(\d+)\n'
    r'( stalls=\d+ [^\n]{1,176})$',re.M)

def events(raw,session=None,interruptions=None):
    # CPU console writers can interleave. Decode only the observed boundary
    # between two complete UI fields, with an entire, verified movement line.
    # Preserve its fields and do not edit or mix the original captures.
    def separate(m):
        sid,goal,actual,frame=map(int,m.groups()[1:5])
        joined=m[1]+m[6]
        check(sid==session and 180<=goal==actual<=579 and frame>2 and
              ROW.fullmatch(joined) and
              raw.rfind(f'raphael-camera: session={sid} start=1,',0,m.start())>=0 and
              raw.find(f'raphael-camera: session={sid} end ok=1 ',m.end())>=0,
              'unverified interrupting lens readback')
        if interruptions is not None:
            interruptions.append(dict(event='ready',session=sid,dac=goal,effective_frame=frame))
        return joined
    if session is not None:raw=AF_INTERRUPTION.sub(separate,raw)
    rows=[]
    for m in ROW.finditer(raw):
        r=dict(zip(FIELDS,map(int,m.groups()[1:])))
        rows.append(dict(event=m[1],**r))
    check(len(rows)==raw.count('p1camui: '),'malformed Camera UI event')
    return rows

def lifetime(rows):
    check(len(rows)>=2 and rows[0]['event']=='begin' and rows[-1]['event']=='end' and
          all(x['event'] in ('tick','ready') for x in rows[1:-1]),'unexpected Camera lifetime')
    a,b=rows[0],rows[-1]
    check(a['id']>0 and a['pid'] and all(a[f]==0 for f in CUMULATIVE),'bad active marker')
    for x,y in zip(rows,rows[1:]):
        check((x['pid'],x['id'])==(y['pid'],y['id']) and x['us']<=y['us'] and
              y['us']-a['us']==y['elapsed'] and all(x[k]<=y[k] for k in CUMULATIVE),
              'regressing or unrelated Camera counters')
        check(y['presented']<=y['visible']<=y['running']<=y['probes']<=y['ticks'] and
              y['stalls']<=y['late']<=y['ticks']+1 and y['capped']<=y['probes'] and
              y['presented']+y['missed']<=y['probes'] and y['first']<=y['elapsed'] and
              y['max']<=y['elapsed'] and y['gap']<=y['elapsed'] and
              bool(y['first'])==bool(y['presented']) and
              bool(y['late'])==(y['max']>=250000) and bool(y['stalls'])==(y['max']>=1000000),
              'impossible Camera counters')
    check([x['probes'] for x in rows if x['event']=='tick']==list(range(10,b['probes']+1,10)),
          'missing intermediate Camera UI observation')
    ready=[x for x in rows if x['event']=='ready']
    check(len(ready)==int(bool(b['presented'])) and (not ready or
          (ready[0]['presented']==1 and ready[0]['elapsed']==ready[0]['first']==b['first'] and
           ready[0]['probes']-1==b['probes']-b['presented']-b['missed'])),'inconsistent first preview')
    return dict(active_ms=b['elapsed']/1000,main_ticks=b['ticks'],main_max_interval_ms=b['max']/1000,
        main_ge250_ms=b['late'],main_ge1000_ms=b['stalls'],samples=b['probes'],
        is_previewing=b['running'],visible_ancestors=b['visible'],presentation_layer=b['presented'],
        first_presentation_sample_ms=b['first']/1000 if b['first'] else None,
        missed_after_first=b['missed'],longest_since_ready_ms=b['gap']/1000,
        censuses_capped=b['capped'],max_census_ms=b['cost']/1000)

def cycle(text,row):
    """Return nothing if a log segment does not contain this complete cycle."""
    if not live.single(text,row):return None
    segment=text.split(live.BEGIN+str(row['cycle']),1)[1].split('argv[1] = K20-P1-camera-',1)[0]
    interruptions=[]
    raw=events(segment,row['session'],interruptions)
    if not raw or not any(r['event']=='end' for r in raw):return None
    installed=None
    if raw[0]['event']=='installed':
        installed=raw.pop(0)
        check(installed['id']==0 and raw and installed['pid']==raw[0]['pid']
              and installed['us']<=raw[0]['us'],'reordered Camera constructor')
    data=lifetime(raw)
    if interruptions:data['interleaved_lens_readbacks']=interruptions
    begin=raw[0]
    check(segment.index('p1camui: begin')<segment.index('p1camui: end') and
          segment.index(live.FIRST)<segment.index('p1camui: end') and
          (not data['presentation_layer'] or segment.index(live.FIRST)<segment.index('p1camui: ready')),
          'inconsistent UI and stream order')
    # Match state observations to independent screen commits on mach_absolute_time.
    frames=[tuple(map(int,m)) for m in live.SWAP.findall(segment)]
    presented=[r for r in raw if r['event']=='ready']
    active=[f for f in frames if begin['us']<=f[-1]<=raw[-1]['us']]
    check(len(active)>1 and all(a[-1]<b[-1] for a,b in zip(active,active[1:])),'no active display interval')
    data.update(cycle=row['cycle'],session=row['session'],active_display_swaps=len(active),
                constructor_to_activation_ms=(begin['us']-installed['us'])/1000 if installed else None)
    clocks=re.findall(r'p1camclock: (open|close) us=(\d+)(?=\s|$)',segment)
    if 'p1camclock:' in segment:
        check([k for k,_ in clocks]==['open','close'] and segment.count('p1camclock:')==2,
              'incomplete or duplicated preview clock')
        op,cl=(int(v) for _,v in clocks)
        check(op<begin['us']<cl<=raw[-1]['us'] and
              (not installed or op<=installed['us']),'inconsistent preview request times')
        data.update(request_to_active_ms=(begin['us']-op)/1000,
                    request_to_observer_ms=(installed['us']-op)/1000 if installed else None,
                    request_to_resign_ms=(raw[-1]['us']-cl)/1000)
        if presented:
            check(presented[0]['us']<cl,'preview after close request')
            data['request_to_preview_ms']=(presented[0]['us']-op)/1000
    if presented:
        t=presented[0]['us']
        after=next((f for f in active if t<=f[1]<=f[2]<=f[3]),None)
        check(after is not None,'preview has no subsequent display swap')
        data['swap_after_ready_ms']=(after[-1]-t)/1000
    return (begin['pid'],begin['id'],begin['us'],raw[-1]['us']),data

def replay(d,cam):
    chunks=[b.decode('utf8','replace').replace('\r','') for b in
            sequences(sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:])))]
    entries=[]
    for row in cam['cycles']:
        matches=[m for t in chunks if (m:=cycle(t,row)) is not None]
        check(matches and all(v==matches[0] for v in matches),'unverified Camera app lifetime')
        entries.append(matches[0])
    check([v['cycle'] for k,v in entries]==[1,2,3] and
          all(a[3]<b[2] and (a[0]!=b[0] or a[1]+1==b[1]) for (a,_),(b,_) in zip(entries,entries[1:])),
          'incorrect lifetimes or foreground order')
    rows=[v for k,v in entries]
    return dict(run=d.name,cycles=rows,main_timer_ms=50,steady_minimum_layer_sample_spacing_ms=200,
                main_ticks=sum(v['main_ticks'] for v in rows),main_ge250_ms=sum(v['main_ge250_ms'] for v in rows),
                main_ge1000_ms=sum(v['main_ge1000_ms'] for v in rows),
                repeated_presentation=all(v['presentation_layer']>=2 and not v['censuses_capped'] for v in rows),
                missing_after_first=sum(v['missed_after_first'] for v in rows),
                camera_layer_pixels_measured=False,physical_taps_tested=False,scene_images=False)

def collect(n):
    from store_camera import archive_preview,MEDIA,SB,REAR,TABLE,ISP
    from store_root import tree_for
    import store_package as pkg
    display=live.collect(n)
    doc=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    result=replay(PRIVATE/'runs'/doc['run'],doc['camera_cycles'])
    trial=P/f'out/validated/ios-{n}'
    image=trial/'root-camcycle.apfs'
    timed=all('request_to_active_ms' in v for v in result['cycles'])
    check(timed==any('request_to_active_ms' in v for v in result['cycles']),'partially timed run')
    if timed:
        from store_root import POOL,U,matches_image
        options=[POOL/digest(image),U/'root-camcycle',*sorted(U.glob('.prior-diag.*/root'))]
        tree=next((f for f in options if (f/'bin/cam-clock').is_file() and matches_image(f,image)),None)
        check(tree is not None,'missing timed preview tree')
        jobs=(tree/'etc/rc.jobs').read_bytes()
        preset,=[v for v in TIMED if jobs==timed_jobs(v)]
        delay=5 if preset=='rapid' else preset
        if preset=='rapid':
            result.update(rapid_reopen=True,requested_foreground_s=[6,6,35],requested_reopen_s=[2,1])
        result.update(prelaunch_wait_s=delay,clock_sha256=digest(tree/'bin/cam-clock'),
                      request_includes_exec=True,initial_probe_period_ms=50)
    else:jobs=CONTROL.read_bytes()
    ref=archive_preview(image,jobs)
    package=doc['installed_source']['package']
    base,meta=pkg.verify(package,False)
    prod=tree_for(meta)
    name='lib/libp1.camera-health.dylib'
    check((ref/'etc/inject.conf').read_bytes()==(prod/'etc/inject.conf').read_bytes()+
          b'/redwood/lib/libp1.camera-health.dylib Camera\n' and (ref/name).is_file() and
          b'p1camui: ' in (ref/name).read_bytes() and not (prod/name).exists(),'wrong Camera UI observer')
    keys=(MEDIA,SB,REAR,TABLE,ISP)
    same=all(digest(ref/key)==digest(prod/key) for key in keys)
    result.update(package=package,production_components_equal=same,
                  same_kernel=digest(base/'kernel.macho')==display['kernel_sha256'],
                  root_sha256=display['root_sha256'],observer_sha256=digest(ref/name),
                  camera_components={k:digest(ref/k) for k in keys})
    write_json(ROOT/f'evidence/p1/camera-health-{n}.json',result)
    return result
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cycle',type=int)
    print(json.dumps(collect(parser.parse_args().cycle),indent=2))
