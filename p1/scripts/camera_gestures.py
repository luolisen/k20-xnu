"""Evaluate Camera.app foreground gesture probes. Export counters only."""
import math,re
from camera_cycles import sequences,callbacks,WORKER_FAULT
from camera_scanout import scanout,TOUCH

FEEDBACK=re.compile(r'P1 focus feedback: seq=(\d+) scan=([01]) stable=([01]) locked=([01]) '
                    r'score=([01]) attached=([01])(?: us=(\d+))?(?=\s|$)')
CONTROL=re.compile(r'P1 control event: key=(\w+) us=(\d+)\b')
INGRESS=re.compile(r'P1 focus ingress: continuous=([01]) roi=([0-9.,-]+) restrict=([01]) overscan=([01]) rc=(-?\d+) us=(\d+)')
NOTE=re.compile(r'P1 focus notification: event=(start|complete|cancel) us=(\d+)\b')
POST=re.compile(r'P1 AF completion: request=(\d+) dac=(\d+) seq=(\d+) rc=(-?\d+) us=(\d+)\b')

PIPELINE=re.compile(r'P1 AF pipeline: paired=(\d+) missed=(\d+) rejected=(\d+) steps=(\d+) dac=(\d+)\b')
def pipeline_metrics(text,moves,final):
    rows=PIPELINE.findall(text)
    if not rows:return None
    paired,missed,rejected,steps,dac=map(int,rows[0])
    gaps=[b[-1]-a[-1] for a,b in zip(moves,moves[1:])]
    return dict(paired=paired,missed=missed,rejected=rejected,steps=steps,dac=dac,
        exposure_intervals=gaps,verified=bool(len(rows)==1 and 0<paired<=steps and not (missed or rejected)
            and final==[(str(dac),str(steps))] and moves and moves[-1][1]==dac
            and all(180<=a<=579 and a==b and ok==1 for a,b,ok,index in moves)
            and all(gap>=2 for gap in gaps)))

def rect_at_zoom(entries,windows,z):
    # 20F66 transforms the normalized rect about the centre of the sensor
    # before truncating to thousandths. The observer prints 5 and 4 decimals.
    if len(entries)!=1 or len(windows)!=1 or z is None or not 1<=z<=16:return False
    x,y,w,h=entries[0]
    if not (0<=x<x+w<=1 and 0<=y<y+h<=1):return False
    expected=(.5+(x-.5)/z,.5+(y-.5)/z,w/z,h/z)
    return all(0<=v<=1000 and math.floor(1000*f-.03)<=v<=math.floor(1000*f+.03)
               for v,f in zip(windows[0],expected))

def feedback_rows(text):
    return [tuple(int(v) if v else None for v in row) for row in FEEDBACK.findall(text)]

def focus_observation(text):
    rows=feedback_rows(text)
    if not rows:return {}
    return dict(samples=len(rows),attached=sum(t[5] for t in rows),
        scans=sum(t[1] for t in rows),stable=sum(t[2] for t in rows),
        positive_scores=sum(t[4] for t in rows),locked=sum(t[3] for t in rows),
        ordered=all(a[0]<b[0] for a,b in zip(rows,rows[1:])),
        consistent=all(not (t[1] and t[2]) and t[5] for t in rows))

def tap_timing(sub,after):
    # Only use timestamps from the real XNU input and control code. A nearby
    # display swap is unrelated to the exact time of a lens operation.
    first=sub.split('P1 gesture end id=',1)[0]
    ups=[int(t) for k,f,t in TOUCH.findall(first) if k=='3' and f=='0']
    events=[(k,int(t)) for k,t in CONTROL.findall(sub)]
    req=[t for k,t in events if k=='AutoFocusNow']
    state=feedback_rows(after)
    entries=[(roi,int(rc),int(t)) for c,roi,restrict,over,rc,t in INGRESS.findall(sub) if c=='0']
    notes=NOTE.findall(sub)
    rects=[]
    for roi,rc,t in entries:
        if rc!=0 or roi.count(',')!=3:continue
        try:rects.append(list(map(float,roi.split(','))))
        except ValueError:pass
    result=dict(control_keys=[k for k,t in events if k!='RegionOfInterestForCameraControls'],
                scan_seen=False,stable_after_scan=False,
                device_rects=rects,completion_ordered=False,
                notifications=[k for k,t in notes])
    if len(ups)==1 and len(entries)==1 and entries[0][2]>=ups[0]:
        result['release_to_device_ms']=(entries[0][2]-ups[0])/1000
    if len(ups)!=1 or len(req)!=1 or req[0]<ups[0] or not after:return result
    result['release_to_command_ms']=(req[0]-ups[0])/1000
    start=next((v for v in state if v[1] and not v[2] and v[5] and v[6] and v[6]>=req[0]),None)
    if not start:return result
    result.update(scan_seen=True,command_to_scan_ms=(start[6]-req[0])/1000)
    stop=next((v for v in state if v[0]>start[0] and not v[1] and v[2] and v[5] and v[6] and v[6]>start[6]),None)
    if stop:
        result.update(stable_after_scan=True,command_to_stable_ms=(stop[6]-req[0])/1000)
        finishes=[int(t) for k,t in notes if k=='complete' and int(t)>=stop[6]]
        if finishes:result['command_to_completion_ms']=(min(finishes)-req[0])/1000
        posts=[tuple(map(int,m)) for m in POST.findall(sub)]
        if len(posts)==1 and POST.search(after):
            ticket,dac,seq,rc,tm=posts[0]
            result['completion_post']=dict(request=ticket,dac=dac,seq=seq,rc=rc,
                after_feedback=seq>=stop[0] and tm>=stop[6])
            starts=[int(t) for k,t in notes if k=='start']
            # The processor and the capture device can each forward the
            # notification. Only one post belongs to the underlying stream.
            result['completion_ordered']=bool(len(entries)==1 and len(rects)==1 and
                 ups[0]<=entries[0][2]<=req[0] and starts and finishes and
                 [k for k,t in notes]==['start']*len(starts)+['complete']*len(finishes) and
                 entries[0][2]<=min(starts)<=max(starts)<=start[6] and
                 ticket>0 and rc==0 and seq==stop[0] and tm>=stop[6] and not stop[3])
    return result

def roundtrip(taps,observer,panel,block):
    if not (observer.get('device_ingress') and observer.get('listeners_registered')
            and panel and panel.get('ordered') and not observer.get('after_join')):return False
    gestures=[g for g in panel['gestures'] if g['id'] not in (2,4)]
    if len(gestures)!=len(taps) or len(POST.findall(block))!=len(taps):return False
    if observer['before_join']!=[n for t in taps for n in t['notifications']]:return False
    last_ticket=last_seq=0
    for t,g in zip(taps,gestures):
        p=t.get('completion_post')
        if not (g['complete'] and g['down']==1 and g['id']==t['id'] and t['completion_ordered']
                and t['settled_readback'] and t['rect_matches_zoom'] and p and p['dac']==t['settled_dac']
                and last_ticket<p['request'] and last_seq<p['seq']):return False
        last_ticket,last_seq=p['request'],p['seq']
    return bool(taps)

def burst_focus(live,session,taps,panel):
    """Separate the input timeline from a slower series of AF commands.

    A new tap can arrive while an older scan is in flight. Only match the
    newest device ROI at the *next* lock, never assign a motor move to a tap
    simply because it happened between its down and the following down.
    """
    if 'P1 gesture timing=burst' not in live:return None
    result=dict(verified=False,operations=[],coalesced=[])
    ids=[t['id'] for t in taps]
    if ids!=[1,8,9,3,5,6,7] or not panel or not panel.get('ordered'):return result
    single=[g for g in panel['gestures'] if g['id'] not in (2,4)]
    if [g['id'] for g in single]!=ids or not all(g['complete'] for g in single):return result
    area=live.partition('P1 gesture timing=burst')[2]
    incoming=[int(m[6]) for m in INGRESS.finditer(area) if m[1]=='0' and m[5]=='0']
    if len(incoming)!=len(ids) or any(a>=b for a,b in zip(incoming,incoming[1:])):return result
    if not all(len(t['device_rects'])==1 and 'release_to_device_ms' in t for t in taps):return result
    locks=[m for m in CONTROL.finditer(area) if m[1]=='LockAFNow']
    if len(locks)!=len(POST.findall(area)) or len(locks)!=len(re.findall(r'key=AutoFocusNow us=',area)):return result
    last=-1
    ticket=seq=finished=0
    for i,lock in enumerate(locks):
        when=int(lock[2])
        index=sum(t<=when for t in incoming)-1
        if index<=last or when<=finished:return result
        t=taps[index]
        if not t['rect_matches_zoom'] or not t['auto_focus']:return result
        part=area[lock.start():locks[i+1].start() if i+1<len(locks) else len(area)]
        cmd=[int(tm) for k,tm in CONTROL.findall(part) if k=='AutoFocusNow']
        post=POST.findall(part)
        if len(cmd)!=1 or len(post)!=1:return result
        current,dac,frame,rc,tm=map(int,post[0])
        notes=NOTE.findall(part)
        started=[int(v) for k,v in notes if k=='start']
        ended=[int(v) for k,v in notes if k=='complete']
        if not (rc==0 and current>ticket and frame>seq and started and ended and
                [k for k,v in notes]==['start']*len(started)+['complete']*len(ended)):return result
        info=feedback_rows(part)
        scan=next((v for v in info if v[1] and not v[2] and v[5] and v[6] and v[6]>=cmd[0]),None)
        stable=next((v for v in info if v[0]==frame and v[1:4]==(0,1,0) and v[5] and v[6]),None)
        if not (scan and stable and when<=cmd[0]<=scan[6]<stable[6]<=tm and
                when<=min(started)<=max(started)<=scan[6] and stable[6]<=min(ended)):return result
        moves=[tuple(map(int,m)) for m in re.findall(r'raphael-af: session='+session+
            r' move target=(\d+) actual=(\d+) success=(\d+) effective-frame=(\d+)',part)]
        final=re.findall(r'focus: the lens at (\d+) after \d+ moves',part)
        if not (moves and all(180<=a<=579 and a==b and ok==1 for a,b,ok,f in moves) and
                all(a[3]<b[3] for a,b in zip(moves,moves[1:])) and final==[str(dac)] and
                moves[-1][1]==dac):return result
        # A coalesced point must have arrived during an earlier scan, with
        # another distinct point superseding it before the next lock.
        for j in range(last+1,index):
            if last<0 or not (last_cmd<incoming[j]<finished and incoming[j+1]<finished):return result
            result['coalesced'].append(ids[j])
        result['operations'].append(dict(tap=ids[index],request=current,dac=dac,moves=len(moves),
            ingress_to_command_ms=(cmd[0]-incoming[index])/1000,command_to_completion_ms=(min(ended)-cmd[0])/1000))
        if 'P1 AF pipeline:' in area:
            finals=re.findall(r'focus: the lens at (\d+) after (\d+) moves',part)
            timing=pipeline_metrics(part,moves,finals)
            if not timing or not timing['verified']:return result
            result['operations'][-1]['pipeline']=timing
        ticket,seq,finished,last,last_cmd=current,frame,max(tm,*ended),index,cmd[0]
    result['verified']=bool(last==len(ids)-1 and {1,9,3,5,6,7}<={r['tap'] for r in result['operations']})
    return result

def nv12_stats(block,rows,callbacks):
    """Only sample counts and absolute-difference counts, never pixel values."""
    marker='Raphael preview SIMD: width=1504 height=1128 ready=1'
    matches=[tuple(map(int,x)) for x in re.findall(
        r'P1 NV12: seq=(\d+) y=(\d+) y_diff=(\d+) uv=(\d+) uv_diff=(\d+) uv_gt1=(\d+)(?=\s|$)',block)]
    complete=bool(callbacks and matches and len(matches)==len(rows)==block.count('P1 NV12:')==
        block.count('P1 crop probe:')==(callbacks+14)//15 and
        block.count('Raphael preview SIMD:')==1 and re.search(re.escape(marker)+r'(?=\s|$)',block) and
        block.index(marker)<block.index('P1 NV12:') and
        all(a[0]<b[0] for a,b in zip(matches,matches[1:])) and
        all(n==r['sequence'] and y==r['samples']==9024 and uv==4512 and
            0<=r['disagree']<=yd<=y and 0<=gt<=ud<=uv
            for (n,y,yd,uv,ud,gt),r in zip(matches,rows)))
    sums=[sum(x[i] for x in matches) for i in range(1,6)]
    y,yd,uv,ud,gt=sums
    lw=sum(r['disagree'] for r in rows)
    return dict(complete=complete,frames=len(matches),luma_bytes=y,luma_different=yd,
                chroma_bytes=uv,chroma_different=ud,luma_gt1=lw,chroma_gt1=gt,
                all_exact=bool(complete and not yd and not ud),
                all_within_one=bool(complete and not gt and not lw))

def analyse(text):
    start='argv[1] = K20-P1-gesture-open'
    done='argv[1] = K20-P1-gesture-done'
    part=text.split(start,1)[-1].split(done,1)[0]
    # If launchd output rotated early, require the actual camera open reply
    # followed by a whole stream and its joined worker in the same capture.
    opened='asked to open camera://: it does' in part
    if opened:part=part.split('asked to open camera://: it does',1)[1]
    stream=re.search(r'raphael-camera: session=(\d+) start=1,.*?setup=(\d+) ms',part)
    if not stream:return None
    block=part[stream.end():]
    join=re.search(r'Raphael stream stop complete: ([0-9.]+) ms, worker-joined=1',block)
    trailing=block[join.end():] if join else ''
    if join:block=block[:join.start()]
    close=re.search(r'raphael-camera: session='+stream[1]+r' end ok=1 stopped=1 cleanup=1 completed=(\d+) delivered=(\d+) elapsed=(\d+) ms',block)
    stop=re.search(r'stream: stop \((\d+) frames, (\d+) pictures given\)',block)
    taps=[]
    live=block[:stop.start()] if stop else block
    ordered=[(int(i),int(n)) for i,n in re.findall(r'^P1 gesture begin id=(\d+) fingers=([12])',live,re.M)]
    for which,n in ordered:
        if n!=1:continue
        key='P1 gesture begin id='+str(which)+' fingers=1'
        if key not in block:continue
        # A lens sweep can finish during a pinch. Keep the active tap until
        # the next single-finger action, never borrow a second tap's result.
        sub=re.split(r'^P1 gesture begin id=\d+ fingers=1\b',live.split(key,1)[1],maxsplit=1,flags=re.M)[0]
        windows=re.findall(r'AFWindowParams = .*?hStart = (\d+);.*?height = (\d+);.*?vStart = (\d+);.*?width = (\d+);',sub)
        request=re.search(r'stream: focus: AutoFocusNow\b[^\n]*value = true',sub)
        after=sub[request.end():] if request else ''
        moves=[tuple(map(int,t)) for t in re.findall(r'raphael-af: session='+stream[1]+r' move target=(\d+) actual=(\d+) success=(\d+) effective-frame=(\d+)',after)]
        final=re.findall(r'focus: the lens at (\d+) after (\d+) moves',after)
        observed=re.findall(r'P1 crop probe: seq=\d+ zoom=([0-9.]+)',sub)
        taps.append(dict(id=which,zoom=float(observed[0]) if observed else None,auto_focus=bool(request),
                         window_xywh=[[int(x),int(y),int(w),int(h)] for x,h,y,w in windows],
                         movement_commands=len(moves),all_read_back=bool(moves and all(180<=a<=579 and a==b and ok==1 for a,b,ok,_ in moves)
                             and all(a[-1]<b[-1] for a,b in zip(moves,moves[1:]))),
                         settled_readback=bool(len(final)==1 and moves and moves[-1][1]==int(final[0][0])),
                         settled_dac=int(final[-1][0]) if final else None,**tap_timing(sub,after)))
        t=taps[-1]
        pipeline=pipeline_metrics(after,moves,final)
        if pipeline is not None:t['pipeline']=pipeline
        t['rect_matches_zoom']=rect_at_zoom(t['device_rects'],t['window_xywh'],t['zoom'])
    rows=[dict(sequence=int(n),zoom=float(z),samples=int(s),disagree=int(w),different_from_1x=int(c))
          for n,z,s,w,c in re.findall(r'P1 crop probe: seq=(\d+) zoom=([0-9.]+) output=1504x1128 samples=(\d+) disagree=(\d+) different_from_1x=(\d+)',block)]
    sent=list(map(int,re.findall(r'^P1 gesture end id=(\d+) sent=1',block,re.M)))
    checked=block.count('P1 gesture gate preview=1 frontmost=1')
    events=re.findall(r'^P1 gesture (gate preview=\d+(?: frontmost=\d+)?|begin id=\d+ fingers=\d+|end id=\d+ sent=\d+|sequence sent=\d+)',block,re.M)
    expected=[]
    for i in sent:
        expected.extend(('gate preview=1 frontmost=1',f'begin id={i} fingers={2 if i in (2,4) else 1}',f'end id={i} sent=1'))
    gestures=sent in ([1,2,3,4],[1,2,3,5,4,6,7],[1,8,9,2,3,5,4,6,7]) and events==expected+['sequence sent=1']
    baseline=[r for r in rows if r['zoom']==1 and not r['different_from_1x']]
    zoom=[r for r in rows if r['zoom']>=1.1 and r['different_from_1x']>0]
    good=bool(rows and all(a['sequence']<b['sequence'] for a,b in zip(rows,rows[1:]))
              and all(1<=r['zoom']<=16 and r['samples']==9024 and r['disagree']==0 and 0<=r['different_from_1x']<=9024
                      and (r['zoom']!=1 or r['different_from_1x']==0) for r in rows))
    applied=bool(gestures and good and baseline and zoom and baseline[0]['sequence']<zoom[0]['sequence'] and
                 baseline[-1]['sequence']>zoom[-1]['sequence'])
    focus=bool(gestures and len(taps)>=2 and all(t['auto_focus'] and t['window_xywh'] and t['all_read_back'] and
               t['settled_dac'] is not None and 180<=t['settled_dac']<=579 for t in taps)
               and all(a['window_xywh']!=b['window_xywh'] for a,b in zip(taps,taps[1:])))
    data=callbacks(block,int(stop[2])) if stop else {}
    if 'Raphael preview SIMD:' in block or 'P1 NV12:' in block:
        data['nv12_comparison']=nv12_stats(block,rows,data.get('callbacks'))
    if 'P1 focus observer:' in block:
        data['focus_observer']=dict(listeners_registered='P1 focus observer: listeners=3' in block,
             device_ingress='P1 focus observer: device ingress enabled' in block,
             before_join=[event for event,t in NOTE.findall(block)],
             after_join=[event for event,t in NOTE.findall(trailing.split('stream: frames begin',1)[0])])
    panel=scanout(block)
    if panel:data['scanout']=panel
    burst=burst_focus(live,stream[1],taps,panel)
    if burst is not None:
        burst['verified'] &= bool(opened and stop and join and close and gestures and applied)
        data['burst_focus']=burst
    data['focus_roundtrip']=bool(focus and opened and stop and close and join and
        roundtrip(taps,data.get('focus_observer',{}),panel,block))
    return dict(session=int(stream[1]),setup_ms=int(stream[2]),open_verified=opened,
                closed=bool(join and close and stop and 'open prefs:root=DISPLAY: it does' in part),
                joined_ms=float(join[1]) if join else None,foreground_checks=checked,gestures_sent=sent,
                all_gestures_sent=gestures,probe_frames=len(rows),peak_zoom=max([r['zoom'] for r in rows],default=None),
                resampled_rows_match=good,zoom_in_and_back=applied,tap_control_chain=focus,
                optical_focus_measured=False,focus_taps=taps,focus_feedback=focus_observation(block),probe_rows=rows,**data)

def evidence(d):
    parts=[b.decode('utf-8','replace').replace('\r','') for b in
           sequences(sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:])))]
    if (d/'kernel.log').exists():parts.append((d/'kernel.log').read_text(errors='replace'))
    rows=[r for t in parts if (r:=analyse(t)) is not None]
    best=max(rows,key=lambda r:(r['closed'],r['open_verified'],r['probe_frames']),default={})
    errors=sorted({key for t in parts for key,pat in [('worker_fault',WORKER_FAULT),('read_error',"kernel's camera has had a fault"),
        ('panic',r'panic\(cpu'),('hang',r'THE KERNEL HUNG'),('session_failed',r'raphael-camera: session=\d+ end ok=0'),
        ('process_crash',r'(?:mediaserverd|com\.apple\.camera).*exited due to signal')]
        if re.search(pat,t)})
    best.update(done=any('argv[1] = K20-P1-gesture-done' in t for t in parts),
                errors=errors,saved_framebuffers=len(list(d.glob('screen-*'))))
    return best
