"""Verify long rear-preview callback intervals against independent counters.
Use only continuous live log spans. No camera images are accessed.
"""
import argparse,json,re
from collections import Counter
import camera_cycles as cycles,camera_health as health,camera_liveness as live
from snapshot import ROOT,PRIVATE,check
from pack_ram import P
from ios_images import digest
from store_recovery import write_json

PHASES=('prior_tail','before_read','read_wait','stats','controls','metadata','publish_metadata',
        'lock','output_gate','pool','map','lsc','render','attach','callback')
KEYS=('n','seq','step','refusals','us','span','cap','queued')
LINE=re.compile('P1cb:'+''.join(' '+key+r'=(\d+)' for key in KEYS)+
                r' parts=(\d+(?:,\d+){14})(?=\s|$)')
WORKER=re.compile(r'P1cpu: worker previous=(\d+) requested=(\d+) result=(-?\d+) current=(\d+)(?=\s|$)')
CPU=re.compile(r'P1cpu: n=(\d+) seq=(\d+) us=(\d+) stats_ns=(\d+) controls_ns=(\d+) valid=([01]) qos=(\d+)(?=\s|$)')

def cpu_samples(segment,events):
    """The CPU clock covers only synchronous statistics and controls.

    Adjacent clock calls do not have the same sampling instant. Retain any
    signed differences instead of clamping or attributing them to the scheduler.
    """
    workers=WORKER.findall(segment)
    rows=CPU.findall(segment)
    check(len(workers)==1 and len(rows)==len(events) and
          segment.count('P1cpu:')==1+len(rows),'unpaired worker samples')
    prev,requested,result,current=map(int,workers[0])
    check(requested in (0,0x19,0x21) and
          segment.index('P1cpu: worker')<segment.index('P1cb:'),'wrong worker origin')
    for row,x in zip(rows,events):
        n,seq,us,stats,control,valid,qos=map(int,row)
        check((n,seq,us)==(x['n'],x['seq'],x['us']) and
              (valid or stats==control==0),'wrong thread or frame')
        wall=x['parts']['stats']+x['parts']['controls']
        x.update(worker_cpu_valid=bool(valid),worker_qos=qos)
        if valid:
            x.update(stats_cpu_ns=stats,controls_cpu_ns=control,
                     serial_wall_minus_cpu_us=round(wall-(stats+control)/1000,3))
    return dict(previous=prev,requested=requested,result=result,current=current,
        requested_class_observed=result==0 and current==(requested or prev),
        stable=all(x['worker_qos']==current for x in events),
        measured=all(x['worker_cpu_valid'] for x in events))

def parse(segment,row):
    events=[]
    for m in LINE.finditer(segment):
        e=dict(zip(KEYS,map(int,m.groups()[:-1])))
        p=dict(zip(PHASES,map(int,m.groups()[-1].split(','))))
        check(abs(sum(p.values())-e['span'])<=8 and e['span']>0 and e['cap']>0,'phase sum or overlap')
        e['parts']=p
        events.append(e)
    check(len(events)==segment.count('P1cb:')==1+row['gaps_ge100_ms'] and events,
          'incomplete callback interval log')
    first=events[0]
    check(first['n']==1 and first['seq']>0 and first['step']==first['refusals']==first['parts']['prior_tail']==0,
          'invalid initial callback')
    span=round(row['callback_elapsed_ms']*1000)
    for prev,x in zip(events,events[1:]):
        step=x['n']-prev['n']
        check(0<step and x['n']<=row['callbacks'] and x['step']>x['refusals'] and
              x['seq']-prev['seq']>=step-1+x['step'] and
              (step>1 or x['seq']-prev['seq']==x['step']) and
              x['us']-prev['us']>=x['span']-1 and (step>1 or abs(x['us']-prev['us']-x['span'])<=1) and
              x['us']<=first['us']+span+6 and x['span']>=100000,'wrong order, sequence or duration')
    gaps=events[1:]
    check(row['gap_statistics_verified'] and (not gaps or
          abs(max(v['span'] for v in gaps)-row['max_gap_ms']*1000)<=6) and
          sum(v['span']>250000 for v in gaps)<=row['gaps_ge250_ms']<=sum(v['span']>=250000 for v in gaps),
          'callback summary mismatch')
    return events

def one(text,row):
    match=health.cycle(text,row)
    if not match:return None
    segment=text.split(live.BEGIN+str(row['cycle']),1)[1].split('argv[1] = K20-P1-camera-',1)[0]
    start=segment.index(f"raphael-camera: session={row['session']} start=1,")
    end=segment.index('Raphael stream stop complete:',start)
    block=segment[start:end]
    check('P1cb:' in block and block.index('P1cb:')<block.index(live.FIRST) and
          block.count('P1cb:')==segment.count('P1cb:'),'unbound callback timing')
    check(cycles.callbacks(block,row['preview_at_stop'])['callbacks']==row['callbacks'],'wrong final counter')
    events=parse(block,row)
    first=events[0];gaps=events[1:]
    stamps=[int(v) for v in re.findall(r'p1camclock: (?:open|close) us=(\d+)',segment)]
    ready,=[v['us'] for v in health.events(segment,row['session']) if v['event']=='ready']
    check(len(stamps)==2 and stamps[0]<=first['us']-first['span']<=first['us']<=ready<stamps[1],
          'preview outside timed request')
    swaps=[int(v[-1]) for v in live.SWAP.findall(segment)]
    for e in gaps:
        a,b=e['us']-e['span'],e['us']
        e['dominant']=max(PHASES,key=e['parts'].get)
        e['ms_from_open']=(b-stamps[0])/1000
        e['after_close_request']=b>=stamps[1]
        e['screen_swaps']=sum(a<t<=b for t in swaps)
        e['longest_overlapping_swap_us']=max((v-u for u,v in zip(swaps,swaps[1:]) if u<b and v>a),default=None)
    data=dict(cycle=row['cycle'],session=row['session'],callbacks=row['callbacks'],
        callback_fps=row['callback_fps'],max_gap_ms=row['max_gap_ms'],ge100_ms=len(gaps),
        ge250_ms=row['gaps_ge250_ms'],first_callback=first,request_to_first_callback_ms=(first['us']-stamps[0])/1000,
        first_to_preview_sample_ms=(ready-first['us'])/1000,intervals=gaps)
    if 'P1cpu:' in segment:
        # A new reservation may start after the foreground worker joined,
        # before the next URL marker. Match its own start, not the URL.
        begin=segment.rfind('stream: frames begin',0,start)
        worker=segment[max(0,begin):end]
        check(worker.count('P1cpu: n=')==segment.count('P1cpu: n='),'unbound CPU samples')
        data['worker']=cpu_samples(worker,events)
    return data

def replay(d,cam):
    check(cam['all_cycles_verified'] and cam['gap_statistics_complete'] and cam['tuned_each_cycle'] and
          not cam['errors'] and not cam['saved_framebuffers'],'incomplete preview metrics')
    chunks=[v.decode('utf8','replace').replace('\r','') for v in
            cycles.sequences(sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:])))]
    result=[]
    for row in cam['cycles']:
        candidates=[a for t in chunks if (a:=one(t,row))]
        check(candidates and all(v==candidates[0] for v in candidates),'conflicting or incomplete preview intervals')
        result.append(candidates[0])
    check([v['cycle'] for v in result]==[1,2,3] and all(a['session']<b['session'] and
          a['first_callback']['us']+round(r['callback_elapsed_ms']*1000)<b['first_callback']['us']
          for a,b,r in zip(result,result[1:],cam['cycles'])),'invalid callback lifetime order')
    gaps=[g for item in result for g in item['intervals']]
    check(sum('worker' in r for r in result) in (0,3),'partial worker coverage')
    return dict(run=d.name,cycles=result,ge100_ms=len(gaps),ge250_ms=sum(r['ge250_ms'] for r in result),
            callbacks=sum(r['callbacks'] for r in result),all_long_intervals_accounted_for=True,
            dominant_counts=dict(Counter(v['dominant'] for v in gaps)),
            max_gap_ms=max(r['max_gap_ms'] for r in result),
            nonconsecutive_reads=sum(v['step']!=1 for v in gaps),
            pool_refusals_in_long_intervals=sum(v['refusals'] for v in gaps),
            units='us unless marked',reader_capture_and_queue_overlap=True,
            thread_cpu_time_measured=all(r.get('worker',{}).get('measured',False) for r in result),
            camera_layer_pixels_measured=False,scene_images=False)

def collect(n):
    from store_root import POOL
    from store_camera import MEDIA
    u=health.collect(n)
    doc=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    d=PRIVATE/'runs'/doc['run']
    image=P/f'out/validated/ios-{n}/root-camcycle.apfs'
    media=POOL/digest(image)/MEDIA
    trial=image.parent
    pinned='--installed-kernel' in (trial/'trial-args').read_text().splitlines()
    check(pinned==(d/'kernel-from-store').is_file() and (not pinned or
          (u['same_kernel'] and (d/'kernel-from-store').read_text().strip()==u['package'])),
          'installed kernel selection mismatch')
    check((u.get('prelaunch_wait_s')==30 or (u.get('prelaunch_wait_s')==5 and u.get('rapid_reopen'))) and
          not u['production_components_equal'] and
          b'P1cb: n=' in media.read_bytes() and digest(media)==u['camera_components'][MEDIA],
          'missing or inconsistent media instrumentation')
    result=replay(d,doc['camera_cycles'])
    check((b'P1cpu: worker' in media.read_bytes())==all('worker' in r for r in result['cycles']),
          'worker probe and log differ')
    result.update(kernel_sha256=doc['kernel_sha256'],root_sha256=doc['root_sha256'],media_sha256=digest(media),
                  same_installed_kernel=u['same_kernel'],installed_kernel_pinned=pinned)
    write_json(ROOT/f'evidence/p1/camera-latency-{n}.json',result)
    print(n,[(k,result[k]) for k in ('callbacks','ge100_ms','ge250_ms','max_gap_ms','dominant_counts',
            'nonconsecutive_reads','pool_refusals_in_long_intervals')])
    return result
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('cycle',type=int)
    collect(ap.parse_args().cycle)
