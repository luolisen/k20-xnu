"""Camera.app preview-only test with no taps in an app and no images saved."""
from pathlib import Path
import plistlib,re,sys
from snapshot import check

CONTROL=Path(__file__).resolve().parents[1]/'src/rc-camcycle'
WORKER_FAULT=r'Raphael stream (?:join failed:|create failed:|worker ended before stop|reentry refused:|previous worker reaped)'
# launchd on 20F66 also emits "exited due to SIGTRAP | sent by exc handler".
# Treat this as a crash even when the sensor and its worker already closed.
ABNORMAL_EXIT=r'[^\n]*exited due to (?:signal\b|SIG[A-Z0-9]+\b|exit\([1-9]\d*\))'
MEDIA_CRASH=r'\bmediaserverd\b'+ABNORMAL_EXIT
CAMERA_CRASH=r'com\.apple\.camera\['+ABNORMAL_EXIT
TIMED=(5,30,'rapid')
def timed_jobs(wait):
    check(wait in TIMED,'unexpected pre-launch interval')
    lines=CONTROL.read_text().splitlines()
    delays=[(i,int(s.split()[-1])) for i,s in enumerate(lines)
            if re.fullmatch(r'/redwood/bin/rwtouch wait \d+',s)]
    check(delays==[(3,5),(6,18),(8,12),(11,32),(13,12),(16,75),(18,12)],'different reference sequence')
    # The rapid preset only shortens waits. No taps in Camera.app, no
    # capture action, same URL pair, final close and post-close grace.
    seconds=(5,6,2,6,1,35,12) if wait=='rapid' else (wait,18,12,32,12,75,12)
    for (idx,_),value in zip(delays,seconds):lines[idx]=f'/redwood/bin/rwtouch wait {value}'
    return ('\n'.join(lines)+'\n').replace('/redwood/bin/battery_test open camera://','/redwood/bin/cam-clock open').replace(
            '/redwood/bin/battery_test open prefs:root=DISPLAY','/redwood/bin/cam-clock close').encode()

def guarded_jobs():
    jobs=CONTROL.read_bytes()
    check(jobs.count(b'/redwood/bin/battery_test open ')==6,'unexpected number of preview requests')
    return jobs.replace(b'/redwood/bin/battery_test open ',b'/redwood/bin/guard-open open ')

def verify(path):
    info=Path('/Volumes/K20P1Build/build/sysimage/rootfs/Applications/Camera.app/Info.plist')
    bundle=plistlib.loads(info.read_bytes())
    check(bundle['CFBundleIdentifier']=='com.apple.camera' and 'camera' in [
        s for row in bundle['CFBundleURLTypes'] for s in row['CFBundleURLSchemes']],'missing Camera URL registration')
    check(bundle['CFBundleExecutable']=='Camera','different camera executable')
    raw=path.read_bytes()
    if b'guard-open' in raw:
        check(raw==guarded_jobs(),'changed guarded preview actions')
        raw=CONTROL.read_bytes()
    if b'cam-clock' in raw:
        check(raw in [timed_jobs(v) for v in TIMED],'changed timestamped preview actions')
        raw=CONTROL.read_bytes()
    lines=raw.decode().splitlines()
    urls=[s.split()[-1] for s in lines if s.startswith('/redwood/bin/battery_test open ')]
    check(urls==['camera://','prefs:root=DISPLAY']*3,'unexpected preview actions')
    check(all(re.fullmatch(r'/redwood/bin/(?:rwtouch wait \d+|battery_test open (?:camera://|prefs:root=DISPLAY)|'
                            r'hello_dyn K20-P1-camera-(?:open-[1-3]|cycles(?:-done)?)|radio-state &|'
                            r'rwtouch wait 45 swipe 0\.5 0\.995 0\.50 0\.35 290)',s) for s in lines)
          and sum('swipe' in s for s in lines)==1 and 'swipe' in lines[2],'preview-only test required')
    print('verified 20F66 Camera URL and three preview cycles')
if __name__=='__main__':
    if sys.argv[1]=='verify':verify(Path(sys.argv[2]))
    elif sys.argv[1]=='guarded':sys.stdout.buffer.write(guarded_jobs())
    elif sys.argv[1]=='timed':sys.stdout.buffer.write(timed_jobs('rapid' if sys.argv[2]=='rapid' else int(sys.argv[2])))
    else:raise SystemExit(2)

def callbacks(block,pictures):
    """Report only one PrimaryScaler lifetime, up to the first joined worker.

    stream_stop prints its counters before locking. A callback already in
    progress can finish before let_go prints the final measured rate.
    """
    rates=[(int(n),float(ms),float(fps)) for n,ms,fps in re.findall(
        r'Raphael output rate: output=PrimaryScaler callbacks=(\d+) elapsed=([0-9.]+) ms fps=([0-9.]+)',block)]
    gaps=[(int(n),float(ms),int(a),int(b)) for n,ms,a,b in re.findall(
        r'Raphael callback gaps: output=PrimaryScaler callbacks=(\d+) max=([0-9.]+) ms ge100=(\d+) ge250=(\d+)',block)]
    if not rates:return dict(callbacks=None,callback_count_verified=False)
    count,elapsed,fps=max(rates)
    ok=(count in (pictures,pictures+1) and elapsed>0 and count>1 and
        abs((count-1)*1000/elapsed-fps)<.011)
    gap=next((v for v in reversed(gaps) if v[0]==count),None)
    verified=bool(gap and 0<=gap[3]<=gap[2]<count and gap[1]>=0 and
                  (gap[2]==0 or gap[1]>=100) and (gap[3]==0 or gap[1]>=250)
                  and (gap[2]>0 or gap[1]<=100) and (gap[3]>0 or gap[1]<=250))
    return dict(callbacks=count,callback_elapsed_ms=elapsed,callback_fps=fps,
                callback_count_verified=ok,callback_minus_stop=count-pictures,
                gap_statistics_verified=verified,max_gap_ms=gap[1] if gap else None,
                gaps_ge100_ms=gap[2] if gap else None,gaps_ge250_ms=gap[3] if gap else None)

LIVE=b'== KERNEL LOG (the kernel is still running) ==\n'
HEAD=256*1024
RING=1024*1024

def caught_up(seq,tail,n,following):
    """Identify the writer passing the oldest byte while USB copies the ring.

    A racing prefix is *newer* than the sampled end. Ignore it only if
    the next independent capture contains the entire disputed prefix
    directly after this end. Never repair bytes inside the retained span.
    """
    if n<65536+4096 or n>len(seq) or n>len(tail) or following is None:return False
    old=seq[-n:]
    # A busy Settings launch can advance by more than one 4 KiB page
    # during the USB copy. Preserve at least 64 KiB of exact overlap.
    # Find the end of the disputed prefix, without ever splicing it in.
    low=0;high=n-65536
    if tail[high:n]!=old[high:]:return False
    while low<high:
        mid=(low+high)//2
        if old[mid:high]==tail[mid:high]:high=mid
        else:low=mid+1
    first=low
    if not first:return False
    _,sep,future=following.read_bytes().partition(LIVE)
    if not sep or len(future)!=HEAD+RING:return False
    later=future[HEAD:];anchor=tail[-4096:]
    at=later.find(anchor)
    return at>=0 and later.find(anchor,at+1)<0 and later.startswith(tail[:first],at+len(anchor))

def sequences(files):
    """Reassemble only exact, unique byte overlaps from compose_live_log().

    loader_return.c keeps its first 256 KiB and rotates the following MiB.
    The loader preamble may change between reads. Never bridge a dropped span.
    """
    seq=None
    files=list(files)
    for i,f in enumerate(files):
        _,sep,now=f.read_bytes().partition(LIVE)
        if not sep or not now or len(now)>HEAD+RING:continue
        if len(now)<HEAD+RING:
            if seq is not None and not now.startswith(seq):yield bytes(seq)
            seq=bytearray(now)
            continue
        tail=now[HEAD:]
        if seq is not None and len(seq)>=4096:
            anchor=seq[-4096:]
            pos=tail.find(anchor)
            if pos>=0 and tail.find(anchor,pos+1)<0:
                n=pos+len(anchor)
                if n<=len(seq) and (tail[:n]==seq[-n:] or
                   caught_up(seq,tail,n,files[i+1] if i+1<len(files) else None)):
                    seq.extend(tail[n:])
                    continue
        if seq is not None:yield bytes(seq)
        # No verified overlap. Drop the static head instead of assigning a
        # marker from before the missing span to a later camera lifetime.
        seq=bytearray(tail)
    if seq is not None:yield bytes(seq)

def auxiliary_sessions(parts,foreground):
    """Count all other sensor streams separately from the marked opens.

    Legacy builds report a stream object's lifetime picture count on stop.
    Only use its per-worker rate line to count additional preview callbacks.
    """
    results={}
    for t in parts:
        for m in re.finditer(r'^raphael-camera: session=(\d+) start=1, .*?setup=(\d+) ms',t,re.M):
            sid=int(m[1])
            if sid in foreground:continue
            part=re.split(r'^raphael-camera: session=\d+ start=1,',t[m.end():],maxsplit=1,flags=re.M)[0]
            joined=re.search(r'Raphael stream stop complete: ([0-9.]+) ms, worker-joined=1',part)
            if joined:part=part[:joined.start()]
            end=re.search(r'raphael-camera: session='+m[1]+r' end ok=1 stopped=1 cleanup=1 completed=(\d+) delivered=(\d+) elapsed=(\d+) ms',part)
            marker=list(re.finditer(r'argv\[1\] = K20-P1-camera-open-([123])|asked to open prefs:root=DISPLAY: it does',t[:m.start()]))
            stage=('after_settings' if marker and marker[-1][1] is None else
                   'during_cycle' if marker else 'before_first_marker' if 'argv[1] = K20-P1-camera-cycles' in t[:m.start()] else 'unknown')
            row=dict(session=sid,phase=stage,setup_ms=int(m[2]),clean=bool(end and joined))
            if end:row.update(dma_completed=int(end[1]),kernel_delivered=int(end[2]),elapsed_ms=int(end[3]))
            counts=re.findall(r'Raphael output rate: output=PrimaryScaler callbacks=(\d+) ',part)
            if counts:row['last_callback_counter']=int(counts[-1])
            elif re.search(r'stream: stop \(\d+ frames, 0 pictures given\)',part):row['last_callback_counter']=0
            prior=results.get(sid)
            if prior is None or (row['clean'],stage!='unknown',len(row))>(prior['clean'],prior['phase']!='unknown',len(prior)):
                results[sid]=row
    return [results[sid] for sid in sorted(results)]

SENSOR_START=re.compile(r'^raphael-camera: session=(\d+) start=1, .*?setup=(\d+) ms',re.M)

def foreground_start(section):
    """Distinguish a cancelled reservation from the first visible output.

    The reservation may have begun before the URL marker. Accept a prefix
    only if each sensor session explicitly delivered zero pictures, stopped,
    restored its resources and joined before the next worker. Preserve it.
    """
    first=section.find('PrimaryScaler: the first picture given')
    starts=list(SENSOR_START.finditer(section,0,len(section) if first<0 else first))
    if not starts:return None,[]
    cancelled=[]
    for a,b in zip(starts,starts[1:]):
        prefix=section[a.end():b.start()]
        stop='stream: stop (0 frames, 0 pictures given)'
        closed=f'raphael-camera: session={a[1]} end ok=1 stopped=1 cleanup=1 '
        joins=list(re.finditer(r'Raphael stream stop complete: ([\d.]+) ms, worker-joined=1\b',prefix))
        if (int(a[1])>=int(b[1]) or len(joins)!=1 or prefix.count('stream: stop (')!=1 or
            prefix.count(stop)!=1 or prefix.count(closed)!=1 or prefix.count('the frames stopped (0)')!=1 or
            prefix.count('stream: frames begin')!=1 or any(k in prefix for k in
            ('P1src:','P1cb:','P1sink: frame','Raphael output rate:','Raphael delivery enter:','P1 NV12:')) or
            not prefix.index(stop)<prefix.index(closed)<prefix.index('the frames stopped (0)')<
            joins[0].start()<prefix.index('stream: frames begin')):
            return None,[]
        cancelled.append(dict(session=int(a[1]),setup_ms=int(a[2]),worker_join_ms=float(joins[0][1]),
                              pictures=0,stream_closed=True))
    return starts[-1],cancelled

def evidence(d):
    """Require one contiguous capture per cycle, without repeating overlapping logs."""
    files=sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:]))
    parts=[b.decode('utf-8','replace').replace('\r','') for b in sequences(files)]
    if (d/'kernel.log').is_file():parts.append((d/'kernel.log').read_bytes().decode('utf-8','replace').replace('\r',''))
    cycles=[];faults=set()
    for t in parts:
        for name,pattern in [('worker_fault',WORKER_FAULT),('read_error',r"kernel's camera has had a fault"),('hang',r'THE KERNEL HUNG'),
                ('panic',r'panic\(cpu'),('timeout',r'raphael-camera: .*timed out'),('stream_failure',r'raphael-camera: session=\d+ end ok=0'),
                ('camera_crash',CAMERA_CRASH),('mediaserverd_crash',MEDIA_CRASH)]:
            if re.search(pattern,t):faults.add(name)
    for i in range(1,4):
        candidates=[]
        for t in parts:
            marker=f'argv[1] = K20-P1-camera-open-{i}'
            if marker not in t:continue
            s=t.split(marker,1)[1].split('argv[1] = K20-P1-camera-',1)[0]
            start,cancelled=foreground_start(s)
            if not start:continue
            end=re.search(r'^raphael-camera: session='+start[1]+r' end ok=([01]) stopped=([01]) cleanup=([01]) completed=(\d+) delivered=(\d+) elapsed=(\d+) ms',s,re.M)
            if not end or end.start()<=start.end():continue
            session=s[start.end():end.start()]
            stop=re.search(r'stream: stop \((\d+) frames, (\d+) pictures given\)',session)
            join=re.search(r'Raphael stream stop complete: ([0-9.]+) ms, worker-joined=1',s[start.end():])
            if not stop or not join:continue
            block=s[start.end():start.end()+join.start()]
            if end.end()>start.end()+join.start() or re.search(r'raphael-camera: session=\d+ start=1',block):continue
            elapsed=int(end[6]);pics=int(stop[2])
            traces=[(int(a),float(b),float(c),int(k)) for a,b,c,k in re.findall(
               r'Raphael frame timing: sequence=(\d+) read=([0-9.]+) .*?total=([0-9.]+) ms graph=1 delivered=(\d+)',session)]
            renders=[float(v) for v in re.findall(r'Raphael delivery enter: frame=\d+ output=PrimaryScaler graph=1 pool=[0-9.]+ ms render=([0-9.]+) ms',session)]
            first='PrimaryScaler: the first picture given' in session
            row=dict(cycle=i,session=int(start[1]),setup_ms=int(start[2]),elapsed_ms=elapsed,
                dma_completed=int(end[4]),kernel_delivered=int(end[5]),frames_at_stop=int(stop[1]),preview_at_stop=pics,
                camera_opened='open camera://: it does' in s,settings_opened='open prefs:root=DISPLAY: it does' in s,
                stream_closed=end.groups()[:3]==('1','1','1'),
                worker_join_ms=float(join[1]),preview_started=first,ordered_samples=len(traces),
                tuning_loaded="the imx586's colour tuning from " in block,
                lsc_cached='Raphael preview LSC cache:' in block,
                session_average_fps=round(1000*pics/elapsed,2) if elapsed else None,
                warm_read_max_ms=max([x[1] for x in traces[1:]],default=None),
                sampled_render_max_ms=max(renders,default=None),
                advancing=len(traces)>=2 and all(a[0]<b[0] and a[3]<b[3] for a,b in zip(traces,traces[1:])))
            row.update(callbacks(block,pics))
            if cancelled:row['cancelled_reservations']=cancelled
            candidates.append(row)
        if candidates:cycles.append(max(candidates,key=lambda x:(x['settings_opened'],x['ordered_samples'])))
    done=any('argv[1] = K20-P1-camera-cycles-done' in t for t in parts)
    clean=bool(done and not faults and len(cycles)==3 and len({r['session'] for r in cycles})==3
               and all(r['stream_closed'] and r['advancing'] and r['camera_opened'] and r['settings_opened']
                 and r['preview_started'] and r['callback_count_verified'] and
                 0<r['preview_at_stop']<=r['callbacks']<=r['kernel_delivered']<=r['dma_completed']
                 for r in cycles))
    extra=auxiliary_sessions(parts,{r['session'] for r in cycles})
    return dict(cycles=cycles,done=done,errors=sorted(faults),all_cycles_verified=clean,
                auxiliary_sessions=extra,auxiliary_sessions_closed=all(r['clean'] for r in extra),
                tuning_loaded=any("the imx586's colour tuning from " in s for s in parts),
                tuned_each_cycle=bool(clean and all(r['tuning_loaded'] and r['lsc_cached'] for r in cycles)),
                gap_statistics_complete=bool(clean and all(r['gap_statistics_verified'] for r in cycles)),
                saved_framebuffers=len(list(d.glob('screen-*'))))
