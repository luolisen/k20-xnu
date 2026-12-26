"""Require a real, matching media worker creation and join around each camera session."""
import argparse,json,re
from snapshot import ROOT,PRIVATE,check
from ios_images import digest
from pack_ram import P
from store_recovery import write_json
import camera_cycles as cam
from camera_liveness import BEGIN,END
from camera_gestures import evidence as gesture_evidence

ACCEPT=re.compile(r'Raphael stream start accepted: id=(\d+) graph=([01])(?=\s|$)')
DONE=re.compile(r'Raphael stream stop complete: (\d+\.\d+) ms, worker-joined=1 id=(\d+)(?=\s|$)')
IDLE=re.compile(r'Raphael stream stop idle: worker-started=0 id=(\d+)(?=\s|$)')
SESSION=re.compile(r'raphael-camera: session=(\d+) start=1,')
CLOSED=re.compile(r'raphael-camera: session=(\d+) end ok=1 stopped=1 cleanup=1 ')
DRAIN=re.compile(r'Raphael prefetch drained: reads=(\d+) taken=(\d+) cancelled=([01])(?=\s|$)')
def drained(t,workers):
    """Bound the final lease against the camera cdev and the actual join."""
    check(len(workers)==len(DRAIN.findall(t))==t.count('Raphael prefetch drained:')==
          t.count('Raphael complete-frame prefetch:')==t.count('the frames stopped ('),
          'incomplete prefetch coverage')
    def unique(pattern,part):
        rows=list(re.finditer(pattern,part))
        check(len(rows)==1,'missing or duplicated '+str(pattern))
        return rows[0]
    result=[]
    previous=0
    for w,joined in zip(workers,DONE.finditer(t)):
        part=t[previous:joined.start()];previous=joined.end()
        start=unique(r'stream: frames begin',part)
        enabled=unique(r'Raphael complete-frame prefetch: enabled=1 bytes=15024120 error=0\b',part)
        stop=unique(r'stream: stop \((\d+) frames, (\d+) pictures given\)',part)
        drain=unique(DRAIN,part)
        end=unique(r'raphael-camera: session='+str(w['session'])+
            r' end ok=1 stopped=1 cleanup=1 completed=(\d+) delivered=(\d+) elapsed=\d+ ms',part)
        final=unique(r'the frames stopped \((\d+)\)',part)
        reads,taken,cancelled=map(int,drain.groups())
        count,shown=map(int,stop.groups())
        complete,delivered=map(int,end.groups())
        frames=int(final[1])
        check(start.start()<enabled.start()<stop.start()<drain.start()<end.start()<final.start() and
              int(joined[2])==w['worker'] and 0<=shown<=count<=frames<=count+1 and
              frames<=taken<=frames+1 and taken<=reads<=taken+1 and reads==delivered<=complete,
              'mismatched worker, sensor delivery, lease or stop order')
        result.append(dict(worker=w['worker'],session=w['session'],reads=reads,taken=taken,
            frames=frames,pictures_at_stop=shown,token_seen=bool(cancelled),unconsumed=reads-taken))
    check(len(result)==len(workers),'missing joined worker')
    return result

def events(t):
    starts=list(ACCEPT.finditer(t));joins=list(DONE.finditer(t));idle=list(IDLE.finditer(t))
    check(len(starts)==t.count('Raphael stream start accepted:')==t.count('stream: frames begin') and
          len(joins)==t.count('Raphael stream stop complete:')==t.count('stream: stop (') and
          len(idle)==t.count('Raphael stream stop idle:') and not re.search(cam.WORKER_FAULT,t),
          'missing, failed or unmatched worker log')
    result=[];extra=[]
    ordered=[*(('begin',m) for m in starts),*(('join',m) for m in joins),*(('idle',m) for m in idle),
             *(('open',m) for m in SESSION.finditer(t)),*(('close',m) for m in CLOSED.finditer(t))]
    current=None;last=0;sessions=set()
    for k,m in sorted(ordered,key=lambda item:item[1].start()):
        if k=='begin':
            check(current is None and int(m[1])==last+1,'overlapping or missing worker')
            current=dict(worker=int(m[1]),graph=bool(int(m[2])))
        elif k=='open':
            check(current and 'session' not in current and int(m[1])>0 and int(m[1]) not in sessions,'no unique worker for sensor')
            current['session']=int(m[1]);sessions.add(current['session'])
        elif k=='close':
            check(current and current.get('session')==int(m[1]) and 'closed' not in current,'wrong sensor shutdown')
            current['closed']=True
        elif k=='join':
            check(current and current.get('closed') and current['worker']==int(m[2]),'join missing or wrong worker')
            current['join_ms']=float(m[1]);last=current['worker'];result.append(current);current=None
        else:
            check(current is None and int(m[1])==last,'idle stop during an active session')
            extra.append(last)
    check(result and current is None,'open or absent worker')
    report=dict(workers=result,idle_stops=extra)
    if 'Raphael prefetch drained:' in t:report['prefetch']=drained(t,result)
    return report

def collect(n):
    doc=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    d=PRIVATE/'runs'/doc['run'];trial=P/f'out/validated/ios-{n}'
    scenario=(trial/'trial-args').read_text().splitlines()[0]
    check(scenario in ('camcycle','camgesture') and doc['manual_return_verified'] and
          not doc['timer_configured'] and doc['returned_store']['installed_slot_verified'] and
          digest(trial/('root-'+scenario+'.apfs'))==doc['root_sha256'] and
          digest(trial/'kernel.macho')==doc['kernel_sha256'],'wrong inputs or unverified return')
    if scenario=='camcycle':
        record=cam.evidence(d)
        check(record==doc['camera_cycles'] and record['all_cycles_verified'] and
              record['auxiliary_sessions_closed'],'incomplete camera run')
        active={r['session']:r['worker_join_ms'] for r in record['cycles']}
        done=END
    else:
        record=gesture_evidence(d)
        check(record==doc['camera_gestures'] and record['done'] and record['closed'] and
              record['open_verified'],'incomplete gesture run')
        active={record['session']:record['joined_ms']}
        done='argv[1] = K20-P1-gesture-done'
    check(not record['errors'] and not record['saved_framebuffers'],'fault or unexpected capture')
    spans=[s.decode(errors='replace').replace('\r','') for s in cam.sequences(sorted(d.glob('live-*.log')))]
    observed=[events(t.split(done,1)[0]) for t in spans if done in t and 'Raphael stream start accepted: id=1 ' in t]
    check(observed and all(r==observed[0] for r in observed),'unverified contiguous worker lifetimes')
    observed=observed[0]
    completed={r['session']:r['join_ms'] for r in observed['workers']}
    check(active.items()<=completed.items(),'different measured sessions')
    report=dict(trial=n,run=d.name,root=doc['root_sha256'],kernel=doc['kernel_sha256'],
                foreground_sessions=sorted(active),**observed)
    write_json(ROOT/f'evidence/p1/camera-lifetime-{n}.json',report)
    print(n,observed)
    return report
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('trial',type=int)
    collect(ap.parse_args().trial)
