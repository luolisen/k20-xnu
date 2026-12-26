"""Measure the 20F66 preview queue and compare timestamps, never pixels."""
import argparse,bisect,json,re
from snapshot import ROOT,PRIVATE,check
from store_recovery import write_json
from store_camera import MEDIA
from store_root import POOL
from ios_images import digest
from camera_metrics import distribution
from camera_liveness import BEGIN
import camera_cycles as cycles,camera_latency as latency

SOURCE=re.compile(r'P1src: n=(\d+) seq=(\d+) us=(\d+) pts=(-?\d+) cpus=(-?\d+),(-?\d+),(-?\d+) wall=(\d+) cpu=(-?\d+)(?=\s|$)')
SINK=re.compile(r'P1sink: (frame|drop) n=(\d+) us=(\d+)(?: pts=(-?\d+) display=(-?\d+) query=(\d+) render=(\d+) changed=([01]))?(?=\s|$)')
def topology(files):
    order=set()
    pairs=set()
    for f in files:
        raw=f.read_bytes()
        order.update(re.findall(rb'cores for the kernel, in the order it takes them: ([\da-f ]+)',raw))
        pairs.update(tuple(int(v,16) for v in t) for t in re.findall(
            rb'cpu (\d+) \(phys id 0x([\da-f]+)\) is a slower core: the scheduler uses it after cpu (\d+) \(phys id 0x([\da-f]+)\)',raw))
    check(order=={b'700 600 500 400 300 200 100'} and pairs=={(4,0x300,3,0x400),(5,0x200,2,0x500),(6,0x100,1,0x600)},
          'unverified physical core order')
    return [int(k,16) for k in order.pop().split()]

SOURCE_WAIT=re.compile(
    r'^hakios: camera: (P1src: n=\d+ seq=\d+ us=\d+ pts=-?\d+ cpus=\d+,\d+,\d+ wall=\d+)'
    r'tl: w (\d+) 0x80000000 0 at (\d+)\n(\d+ cpu=\d+)$',re.M)

def source(segment,row,observed,interruptions=None):
    # The console split a decimal field in trial 106. Require the same
    # sequence and delivery count in the independent timing line, as well
    # as the surrounding screen submission and ordered swap for that ID.
    def separate(m):
        joined=m[1]+m[4]
        line=SOURCE.fullmatch(joined)
        check(line,'invalid split source record')
        n,seq,t,pts,a,b,c,wall,cpu=map(int,line.groups())
        idx,at=int(m[2]),int(m[3])
        pre=segment[:m.start()];post=segment[m.end():]
        sent=re.findall(r'^tl: s '+str(idx)+r' at (\d+)$',pre,re.M)
        shown=re.findall(r'^tl: v '+str(idx)+r' ready (\d+) shown (\d+) done (\d+)$',post,re.M)
        control=re.findall(r'^hakios: camera: Raphael frame timing: sequence='+str(seq)+
            r' read=\d+\.\d\d stats=(\d+)\.(\d\d) control=(\d+)\.(\d\d) [^\n]+ graph=1 delivered='+str(n)+r'$',post,re.M)
        check(len(sent)==len(shown)==len(control)==1,'unpaired source interruption')
        ready,visible,done=map(int,shown[0])
        si,sf,ci,cf=map(int,control[0])
        check(int(sent[0])<=t<=at<=ready<=visible<=done and
              abs(wall-(si+ci)*1000-(sf+cf)*10)<=10,'inconsistent source timing')
        if interruptions is not None:
            interruptions.append(dict(n=n,seq=seq,id=idx,at_us=at,wall_us=wall))
        return joined
    segment=SOURCE_WAIT.sub(separate,segment)
    frames=[list(map(int,v)) for v in SOURCE.findall(segment)]
    check(len(frames)==segment.count('P1src:')==row['callbacks'],'source line coverage')
    for i,(n,seq,t,pts,a,b,c,wall,cpu) in enumerate(frames):
        check(n==i+1 and seq>0 and t>0 and min(a,b,c)>=0 and max(a,b,c)<7 and wall>0 and cpu>=0,
              'invalid source clock')
        if i:
            prev=frames[i-1]
            check(seq>prev[1] and t>prev[2],'out-of-order input')
    for e in [observed['first_callback'],*observed['intervals']]:
        n,seq,t,pts,a,b,c,wall,cpu=frames[e['n']-1]
        check((n,seq,t)==(e['n'],e['seq'],e['us']) and
              abs(wall-e['parts']['stats']-e['parts']['controls'])<=1 and
              cpu==e['stats_cpu_ns']+e['controls_cpu_ns'],'worker counter mismatch')
    return frames

WAIT_INTERRUPTION=re.compile(
    r'^(?:hakios: camera: )?(P1sink: frame n=\d+ us=\d+ pts=-?\d+ display=-?\d+ (?:query=\d+ render=\d+)?)'
    r'tl: w (\d+) 0x80000001 0 at (\d+)\n((?:query=\d+ render=\d+)? changed=[01])\n'
    r'(tl: w \2 0x80000000 0 at (\d+))$',re.M)
SWAP_INTERRUPTION=re.compile(
    r'^hakios: camera: (P1sink: frame n=\d+ us=\d+ pts=-?\d+ display=-?\d+ query=\d+ render=\d+)'
    r'tl: v (\d+) ready (\d+) shown (\d+) done (\d+)\n( changed=[01])$',re.M)
WAIT_END=re.compile(
    r'^hakios: camera: (P1sink: frame n=\d+ us=\d+ pts=-?\d+ display=-?\d+)'
    r'tl: w (\d+) 0x80000000 0 at (\d+)\n( query=\d+ render=\d+ changed=[01])$',re.M)

def sink(segment,interruptions=None,swaps=None):
    # Accept the entire paired timeline record at the observed field
    # boundary only. Neither the console bytes nor the source trace change.
    def separate(m):
        ident,start,end=map(int,(m[2],m[3],m[6]))
        joined=m[1]+m[4]
        row=SINK.fullmatch(joined)
        check(row,'invalid wait split')
        n,t,query,render=map(int,(row[2],row[3],row[6],row[7]))
        nxt=SINK.search(segment,m.end())
        check(ident>0 and t+query+render-1<=start<end
              and nxt and int(nxt[2])==n+1 and int(nxt[3])>end,'inconsistent timeline interruption')
        if interruptions is not None:
            interruptions.append(dict(n=n,id=ident,begin_us=start,end_us=end))
        return joined+'\n'+m[5]
    segment=WAIT_INTERRUPTION.sub(separate,segment)
    def separate_end(m):
        joined=m[1]+m[4];row=SINK.fullmatch(joined)
        check(row,'invalid completed wait split')
        n,t,query,render=map(int,(row[2],row[3],row[6],row[7]))
        ident,at=int(m[2]),int(m[3])
        pre=segment[:m.start()];post=segment[m.end():]
        shown=re.findall(r'^tl: v (\d+) ready \d+ shown \d+ done (\d+)$',pre,re.M)
        sent=re.findall(r'^tl: s (\d+) at (\d+)$',pre,re.M)
        after=re.search(r'^tl: v (\d+) ready (\d+) shown (\d+) done (\d+)$',post,re.M)
        nxt=SINK.search(post)
        check(shown and sent and after and nxt and int(shown[-1][0])==ident and
              int(sent[-1][0])==ident+1==int(after[1]) and int(shown[-1][1])<=int(sent[-1][1])<=
              int(after[2])<=int(after[3])<=int(after[4]) and
              int(sent[-1][1])<=t and t+query+render-1<=at<int(after[4])<int(nxt[3]) and
              int(nxt[2])==n+1,'completed wait outside adjacent submissions')
        if interruptions is not None:interruptions.append(dict(n=n,id=ident,end_us=at,next_swap_us=int(after[4])))
        return joined
    segment=WAIT_END.sub(separate_end,segment)
    def separate_swap(m):
        joined=m[1]+m[6]
        row=SINK.fullmatch(joined)
        check(row,'invalid swap split')
        n,t,query,render=map(int,(row[2],row[3],row[6],row[7]))
        ident,ready,shown,done=map(int,m.groups()[1:5])
        sent=re.findall(r'^tl: s '+str(ident)+r' at (\d+)$',segment[:m.start()],re.M)
        before=re.findall(r'^tl: v (\d+) ready \d+ shown \d+ done (\d+)$',segment[:m.start()],re.M)
        after=re.search(r'^tl: v (\d+) ready \d+ shown \d+ done (\d+)$',segment[m.end():],re.M)
        nxt=SINK.search(segment,m.end())
        check(len(sent)==1 and before and after and int(before[-1][0])+1==ident==int(after[1])-1
              and int(before[-1][1])<done<int(after[2]) and int(sent[0])<=ready<=shown<=done
              and t+query+render-1<=done and nxt and int(nxt[2])==n+1 and int(nxt[3])>done,
              'inconsistent swap interruption')
        if swaps is not None:swaps.append(dict(n=n,id=ident,ready_us=ready,shown_us=shown,done_us=done))
        return joined
    segment=SWAP_INTERRUPTION.sub(separate_swap,segment)
    rows=[]
    for m in SINK.finditer(segment):
        kind=m[1];n,t=int(m[2]),int(m[3])
        check((kind=='drop')==(m[4] is None) and n and t,'incomplete sink event')
        if rows:check(n==rows[-1][0]+1 and t>=rows[-1][1],'missing, repeated or unordered sink event')
        rows.append([n,t,*map(int,m.groups()[3:])] if kind=='frame' else [n,t])
    check(rows and len(rows)==segment.count('P1sink:'),'missing or corrupt sink log')
    return rows

def delta(t):
    return distribution([(b-a)/1000 for a,b in zip(t,t[1:])])

def source_history(frames,events):
    # Display history is stamped in the original source time domain.
    # A reused sink may briefly return a timestamp from the previous open.
    # Do not credit those samples to the new session, or round the input
    # PTS into an exact match when comparing the two clock domains.
    stamps=[r[3] for r in frames]
    check(stamps and stamps[0]>=0 and all(a<b for a,b in zip(stamps,stamps[1:])),
          'source PTS not increasing')
    observed=[v for v in events if len(v)>2]
    check(observed,'no queue inputs')
    present=set(stamps);history=[];other=[];offset=[]
    for v in observed:
        n,t,pts,shown=v[:4]
        if pts>=0:
            i=bisect.bisect_left(stamps,pts)
            offset.append(min((pts-p for p in stamps[max(i-1,0):i+1]),key=abs))
        if shown in present:
            if not history or shown!=history[-1][3]:history.append(v)
        elif shown>=0:
            other.append(dict(event=n,pts_us=shown,before_first_current=not history))
    gaps=[b[1]-a[1] for a,b in zip(history,history[1:])]
    if history:gaps.append(observed[-1][1]-history[-1][1])
    return dict(current_changes=len(history),noncurrent=other,
        first_current_ms=(history[0][1]-observed[0][1])/1000 if history else None,
        first_current_us=history[0][1] if history else None,
        current_advancing=len(history)>1 and all(a[3]<b[3] for a,b in zip(history,history[1:])),
        max_current_interval_ms=max(gaps)/1000 if gaps else None,
        current_ge250_ms=sum(x>=250000 for x in gaps) if gaps else None,
        current_ge1000_ms=sum(x>=1000000 for x in gaps) if gaps else None,
        nearest_source_abs_offset=distribution([abs(v)/1000 for v in offset]),
        nearest_source_signed_range_us=[min(offset),max(offset)] if offset else None)

def summarize(frames,events):
    sampled=[r for r in events if len(r)>2]
    check(sampled,'no render activity')
    srcpts=[f[3] for f in frames];inpts=[v[2] for v in sampled]
    shown=[v for v in sampled if v[3]>=0];changes=[]
    for v in shown:
        if not changes or changes[-1][3]!=v[3]:changes.append(v)
    srcset=set(v for v in srcpts if v>=0);inset=set(v for v in inpts if v>=0)
    advances=[b[3]>a[3] for a,b in zip(changes,changes[1:])]
    same=sum(v[6] for v in sampled[1:])==0
    waits=[b[1]-a[1] for a,b in zip(changes,changes[1:])]
    if changes:waits.append(sampled[-1][1]-changes[-1][1])
    groups={}
    for n,seq,t,pts,a,b,c,wall,cpu in frames:
        # Only endpoint observations are available. Do not assign the
        # intervening execution to a CPU or exclude a migration in between.
        name='changed' if len({a,b,c})>1 else ('prime' if a==0 else 'performance' if a<4 else 'little')
        groups.setdefault(name,[]).append((wall/1000,cpu/1000000))
    return dict(source_frames=len(frames),render_inputs=len(sampled),reported_drops=len(events)-len(sampled),
        input_unique_pts=len(inset),source_unique_pts=len(srcset),
        input_matches_source=sum(v in srcset for v in inpts),single_sink_observed=same,
        sink_changes=sum(v[6] for v in sampled[1:]),source_intervals=delta([f[2] for f in frames]),
        render_input_intervals=delta([v[1] for v in sampled]),
        query_cost=distribution([v[4]/1000 for v in sampled]),render_call_cost=distribution([v[5]/1000 for v in sampled]),
        history_samples=len(shown),history_changes=len(changes),history_backwards=advances.count(False),
        history_matches_render_input=sum(v[3] in inset for v in changes),
        history_matches_source=sum(v[3] in srcset for v in changes),
        history_advancing=bool(same and len(changes)>1 and all(advances)),
        history_invalid_after_start=sum(r[3]<0 and r[1]>changes[0][1] for r in sampled) if changes else None,
        max_observed_without_history_change_ms=max(waits)/1000 if waits else None,
        observed_ge250_ms=sum(v>=250000 for v in waits) if waits else None,
        observed_ge1000_ms=sum(v>=1000000 for v in waits) if waits else None,
        query_intervals_at_history_change=delta([v[1] for v in changes]),
        repeated_history_before_change=sum(b[3]==a[3] for a,b in zip(shown,shown[1:])),
        first_observed_history_ms=(changes[0][1]-sampled[0][1])/1000 if changes else None,
        last_change_to_last_input_ms=(sampled[-1][1]-changes[-1][1])/1000 if changes else None,
        source_stats_and_controls_by_cpu_samples={k:dict(wall=distribution([v[0] for v in vals]),
            thread_cpu=distribution([v[1] for v in vals])) for k,vals in sorted(groups.items())})

def one(t,row):
    observed=latency.one(t,row)
    if not observed:return None
    section=t.split(BEGIN+str(row['cycle']),1)[1].split('argv[1] = K20-P1-camera-',1)[0]
    interruptions=[]
    src_interruptions=[]
    swaps=[]
    frames=source(section,row,observed,src_interruptions);events=sink(section,interruptions,swaps)
    result=summarize(frames,events)
    if swaps:result['interleaved_swaps']=swaps
    result['interleaved_waits']=interruptions
    result['interleaved_source_waits']=src_interruptions
    result['source_history']=source_history(frames,events)
    clocks=re.findall(r'p1camclock: (open|close) us=(\d+)(?=\s|$)',section)
    check([k for k,_ in clocks]==['open','close'],'missing foreground clocks')
    start,end=[int(v) for _,v in clocks]
    first=next(e[1] for e in events if len(e)>2)
    current=result['source_history']['first_current_us']
    check(start<first<end and (current is None or first<=current<end),'invalid queue timing')
    result['request_to_first_queue_input_ms']=(first-start)/1000
    result['request_to_first_current_history_ms']=(current-start)/1000 if current is not None else None
    result['_source_pts']=set(f[3] for f in frames)
    return dict(cycle=row['cycle'],session=row['session'],first_event=events[0][0],
                last_event=events[-1][0],**result)

def collect(n):
    lat=latency.collect(n)
    doc=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    d=PRIVATE/'runs'/doc['run'];files=sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:]))
    media=POOL/doc['root_sha256']/MEDIA
    check(lat['thread_cpu_time_measured'] and digest(media)==lat['media_sha256'] and
          all(v in media.read_bytes() for v in (b'P1src:',b'P1sink: frame',b'P1sink: ready methods=3 extrapolate=0')),
          'wrong queue monitor')
    chunks=[b.decode('utf8','replace').replace('\r','') for b in cycles.sequences(files)]
    check(any('P1sink: ready methods=3 extrapolate=0' in c for c in chunks) and
          not any('P1sink: unavailable' in c for c in chunks),'queue monitor unavailable')
    reports=[]
    for row in doc['camera_cycles']['cycles']:
        matches=[s for t in chunks if (s:=one(t,row))]
        check(matches and all(v==matches[0] for v in matches),'incomplete or conflicting queue data')
        reports.append(matches[0])
    check(len(reports)==3 and all(a['last_event']<b['first_event'] for a,b in zip(reports,reports[1:])),
          'missing cycles or reused event IDs')
    previous=set()
    for r in reports:
        for old in r['source_history']['noncurrent']:
            old['matches_previous_source']=old['pts_us'] in previous
        previous=r.pop('_source_pts')
    evidence=dict(run=d.name,kernel=doc['kernel_sha256'],media=lat['media_sha256'],
        logical_to_mpidr=topology(files),cycles=reports,extrapolation=False,images=False,
        history_sampled_at_input=True,physical_pixels_verified=False)
    write_json(ROOT/f'evidence/p1/camera-queue-{n}.json',evidence)
    print(n,[(r['source_frames'],r['render_inputs'],r['history_changes'],r['history_advancing']) for r in reports])
    return evidence

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('trial',type=int)
    collect(p.parse_args().trial)
