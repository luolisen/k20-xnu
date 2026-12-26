"""Replay Camera.app switches from overlapping USB reads. Export counts and timing only."""
import argparse,hashlib,json,re
from snapshot import PRIVATE,ROOT,check
from pack_ram import P,unpack_xnup
from ios_images import digest
from store_recovery import write_json
import front_travel as tr,front_survey as survey,front_return as repair
import camera_cycles as cam,field_link as link

MOTOR=re.compile(r'^p1front: cycle=(\d+) leg=([01]) setup=([01]) moved=([01]) release=([01]) up=([01]) fault=([01])$',re.M)
VIEW=re.compile(r'^p1flip: view us=(\d+) front=(\d+) back=(\d+) shown=(\d+) sent=(\d+)$',re.M)
TRIGGER=re.compile(r'^p1flip: send=([12]) us=(\d+) front=(\d+) back=(\d+)$',re.M)
FRAMES=re.compile(r'^raphael-(front|camera): session=(\d+) end ok=([01]) stopped=([01]) cleanup=([01]) completed=(\d+) delivered=(\d+) elapsed=(\d+) ms$',re.M)
PLANE=re.compile(r"^hakios: camera: P1front: nv12 seq=(\d+) n=(\d+) y=(\d+)/(\d+)/(\d+) uv=(\d+)/(\d+) cache=([01]) shading=([01])$",re.M)
TUNED="the s5k3t2's colour tuning from /redwood/fw/camera-s5k3t2.isp: 4 colour matrices' lights, 4 lens shadings'"
def rendered(t):
    samples=[tuple(map(int,m)) for m in PLANE.findall(t)]
    simd=[tuple(map(int,v)) for v in re.findall(r'^hakios: camera: Raphael preview SIMD: width=(\d+) height=(\d+) ready=([01])$',t,re.M)]
    selected=t.find('P1front: graph sensor=2')
    released=t.find('raphael-front: persistent drain=1',selected)
    stream=t[selected:released] if 0<=selected<released else ''
    return dict(tuning=t.count(TUNED)==stream.count(TUNED)==1 and 'no colour tuning for the s5k3t2' not in t,
        vector=simd,planes=samples,valid=bool(len(samples)>=2 and PLANE.findall(stream)==PLANE.findall(t) and
        len(samples)==t.count('P1front: nv12 seq=') and all(b[0]>a[0] for a,b in zip(samples,samples[1:])) and
        all(n==94*70 and 0<=lo<=avg<=hi<=255 and 0<=u<=255 and 0<=v<=255 and cached==lsc==1
            for seq,n,lo,avg,hi,u,v,cached,lsc in samples)),
        spatial_range=any(row[4]>row[2] for row in samples),
        changed=len({row[2:7] for row in samples})>1)
def project(table,offset,gap,v,down,local=True):
    idx,e,q=survey.locate(table,v)
    direct=bool(any(v) and all(-32768<=x<=32767 for x in v) and 16*e<=9*gap)
    valid=direct
    if not direct and down and 6144<=q<9216:
        shifted=[x-y+z for x,y,z in zip(v,offset,table[0])]
        j,b,s=survey.locate(table,shifted)
        valid=16*b<=9*gap and abs(s-q)<=1024 and all(-32768<=x<=32767 for x in shifted)
    zero=direct and idx==0 and v[2]<0 and any(max(abs(x-y) for x,y in zip(v,w))<510 for w in (offset,table[0]))
    if local:
        zero=direct and idx==0 and v[2]<0 and all(abs(x-y)<lim for x,y,lim in zip(v,table[0],(3000,4500,3000)))
    top=direct and idx>=8 and q>=8192 and v[2]>0 and all(abs(x-y)<lim for x,y,lim in zip(v,table[8],(3000,6000,3000)))
    return q,valid,direct,zero,top
def motor(t,local=True):
    marks=list(MOTOR.finditer(t));results=[]
    if not marks:return []
    table,offset,gap=repair.geometry()
    for i,match in enumerate(marks):
        part=t[match.end():marks[i+1].start() if i+1<len(marks) else len(t)]
        cycle,j,setup,moved,release,up,fault=map(int,match.groups())
        result=dict(cycle=cycle,leg=j,setup=setup,moved=moved,release=release,up=up,fault=fault,passed=False)
        results.append(result)
        c=tr.fields(tr.CTRL,'leg command pwm edges power_us wake_us first_us high_us brake_us duration_us cutoff early_limit off low',part)
        p=tr.fields(tr.POS,'leg samples valid best_q10 last_q10 after span endpoint post_q10 restored fault',part)
        if len(c)!=1 or len(p)!=1:continue
        c,p=c[0],p[0]
        result.update(control=c,position=p,fault_name=tr.FAULTS[p['fault']] if p['fault']<len(tr.FAULTS) else 'unknown')
        groups=tr.receive(tr.GROUP,part);motion=tr.receive(tr.SAMPLE,part)
        def point(v):return project(table,offset,gap,v,j,local)
        quiet=[]
        for group in (2*j,2*j+1):
            rows=[a for a in groups if a[0]==group];values=[point(a[2:]) for a in rows]
            q=[a[0] for a in values]
            stable=all(max(abs(a-b) for a,b in zip(v[2:],rows[0][2:]))<510 and
                       1024*sum((a-b)**2 for a,b in zip(v[2:],rows[0][2:]))<gap for v in rows)
            quiet.append(dict(count=len(rows),stable=stable,ordered=[v[1] for v in rows]==list(range(len(rows))),
                distinct=len({v[2:] for v in rows}),top=sum(a[4] for a in values),zero=sum(a[3] for a in values),
                valid=sum(a[1] for a in values),range_q10=[min(q),max(q)] if q else [],
                mean_q10=(sum(q)+len(q)//2)//len(q) if q else None))
        points=[point(a[3:6]) for a in motion]
        verified=sum(a[1] and a[0]==v[6] for a,v in zip(points,motion))
        q=[a[0] for a in points];times=[a[2] for a in motion]
        result.update(before=quiet[0],after=quiet[1],projections_verified=verified,
            corroborated=sum(a[1] and not a[2] for a in points),progress_q10=q,timestamps_us=times)
        end=825000 if j else 820000
        n=8 if j else 32
        if not q or not quiet[0]['count'] or not quiet[1]['count']:continue
        best=quiet[0]['mean_q10'];direction=True
        for val in q:
            direction &= (val-best if j else best-val)<=144
            best=(min if j else max)(val,best)
        result['passed']=bool(tr.unambiguous(part,(tr.CTRL,tr.POS,tr.GROUP,tr.SAMPLE)) and j==c['leg']==p['leg'] and
            moved==setup==release==1 and not fault and up==1-j and len(groups)==n+8 and
            all(v['stable'] and v['ordered'] and v['count']==v['valid']==count and v['distinct']>1 and
                v['range_q10'][1]-v['range_q10'][0]<=24 for v,count in zip(quiet,(n,8))) and
            quiet[0]['top' if j else 'zero']==n and quiet[1]['zero' if j else 'top']==8 and
            p['post_q10']==quiet[1]['mean_q10'] and p['span']==quiet[1]['range_q10'][1]-quiet[1]['range_q10'][0] and
            c['command']==c['pwm']==c['off']==c['low']==p['restored']==p['endpoint']==1 and
            c['edges']==3 and not c['cutoff'] and not c['early_limit'] and not p['fault'] and p['after']==8 and
            all(1000<=c[k]<=1600 for k in ('power_us','wake_us')) and 0<c['first_us']<=5000 and
            50000<=c['high_us']<=53000 and end-50000<=c['brake_us']<=end-47000 and
            end<=c['duration_us']<=end+2500 and 0<=c['duration_us']-times[-1]<=18000 and
            [a[:2] for a in motion]==[(j,k) for k in range(len(q))] and p['valid']==p['samples']==verified==len(q) and
            direction and p['best_q10']==best and p['last_q10']==q[-1] and 0<times[0]<=18000 and
            all(4500<=b-a<=18000 for a,b in zip(times,times[1:])) and
            all(abs(b-a)<=1024 for a,b in zip(q,q[1:])) and len({v//1024 for v in q})>=9)
    return results
def graph_rates(t):
    # output_rate also runs every 300 callbacks. A faster graph may have
    # periodic reports before the final counters at the joined stop.
    rates=[]
    for piece in re.split(r'^hakios: camera: P1front: graph sensor=\d+$',t,flags=re.M)[1:]:
        block,joined,_=piece.partition('Raphael stream stop complete:')
        stops=re.findall(r'^hakios: camera: stream: stop \(\d+ frames, (\d+) pictures given\)$',block,re.M)
        if not joined or len(stops)!=1:continue
        s=cam.callbacks(block,int(stops[0]))
        if not s['callback_count_verified'] or not s['gap_statistics_verified']:continue
        records=list(map(int,re.findall(r'Raphael output rate: output=PrimaryScaler callbacks=(\d+)',block)))
        if records[:-1]!=list(range(300,s['callbacks']+1,300)) or records[-1]!=s['callbacks']:continue
        rates.append(dict(callbacks=s['callbacks'],elapsed_ms=s['callback_elapsed_ms'],fps=s['callback_fps'],
                          max_gap_ms=s['max_gap_ms'],ge100=s['gaps_ge100_ms'],ge250=s['gaps_ge250_ms']))
    return rates
def analyse(t,local=True,tuned=False):
    legs=motor(t,local)
    views=[tuple(map(int,v)) for v in VIEW.findall(t)]
    flips=[tuple(map(int,v)) for v in TRIGGER.findall(t)]
    graphs=[int(v) for v in re.findall(r'^hakios: camera: P1front: graph sensor=(\d+)$',t,re.M)]
    formats=[list(map(int,v)) for v in re.findall(r'^camera_avtest:   [^\n]*, position ([12]), (\d+) formats$',t,re.M)]
    counts=[int(v) for v in re.findall(r'^camera_avtest: (\d+) video device\(s\)$',t,re.M)]
    frames=[]
    for m in FRAMES.finditer(t):
        a=m.groups()
        frames.append(dict(sensor=a[0],**dict(zip('session ok stopped cleanup completed delivered elapsed_ms'.split(),map(int,a[1:])))))
    front=[x for x in frames if x['sensor']=='front']
    rates=graph_rates(t)
    starts=[int(x) for x in re.findall(r'Raphael stream start accepted: id=(\d+) graph=',t)]
    joins=[int(x) for x in re.findall(r'Raphael stream stop complete: [\d.]+ ms, worker-joined=1 id=(\d+)',t)]
    shown=[sum(1 for ts,a,b,s,n in views if s and n==k and (a and not b if k==1 else b and not a)) for k in range(3)]
    faults=dict(selection=t.count('Raphael sensor 2 selection failed'),worker=len(re.findall(cam.WORKER_FAULT,t)),
        frame=t.count('raphael-front: session frame timeout'),dma=t.count('raphael-front: persistent DMA fault')+t.count('raphael-front: emergency sensor reset/DMA halt'),
        crash=len(re.findall(cam.MEDIA_CRASH+'|'+cam.CAMERA_CRASH,t)),panic=t.count('panic(cpu'))
    image=rendered(t)
    # Check causality in the reassembled stream, including UI state and the
    # drain before the second motor command. A detached view is not proof.
    seq=('P1front: graph sensor=1','front=0 back=1 shown=1 sent=0','p1flip: send=1 ',
         'P1front: graph sensor=2','p1front: cycle=1 leg=0 ', 'S5K3T2 real ID result=0 bytes=3142',
         'front=1 back=0 shown=1 sent=1','p1flip: send=2 ','raphael-front: session=1 end ok=1 stopped=1 cleanup=1',
         'raphael-front: persistent drain=1','p1front: cycle=1 leg=1 ','P1front: graph sensor=1',
         'front=0 back=1 shown=1 sent=2','p1camui: end ','K20-P1-front-complete')
    at=0
    for key in seq:
        at=t.find(key,at)
        if at<0:break
        at+=len(key)
    ordered=at>=0 and all(b[0]>a[0] for a,b in zip(views,views[1:])) and len(flips)==2 and (
        flips[0][2:]==(0,1) and flips[1][2:]==(1,0) and flips[0][1]<flips[1][1])
    passed=bool(counts==[2] and sorted(k for k,n in formats if n>0)==[1,2] and
        ordered and all(shown) and [v[0] for v in flips]==[1,2] and graphs==[1,2,1] and
        (not tuned or (image['tuning'] and image['valid'] and image['vector']==[(1504,1128,1)]*3)) and
        [(l['cycle'],l['leg']) for l in legs]==[(1,0),(1,1)] and all(l['passed'] for l in legs) and
        len(front)==1 and front[0]['completed']>=front[0]['delivered']>1 and
        [x['sensor'] for x in frames[-3:]]==['camera','front','camera'] and
        all(v['ok']==v['stopped']==v['cleanup']==1 for v in frames) and starts==joins and len(starts)>=3 and
        len(rates)==3 and 1<rates[1]['callbacks']<=front[0]['delivered'] and
        t.count('S5K3T2 real ID result=0 bytes=3142')==1 and t.count('front ID probe MATCHED; restore verified')==1 and
        'p1camui: end ' in t and 'K20-P1-front-complete' in t and not any(faults.values()))
    return dict(passed=passed,devices=counts,formats=formats,graph_order=graphs,flip_requests=flips,
        ordered=ordered,render=image,require_tuning=tuned,
        presented_samples=shown,sessions=frames,rates=rates,workers=starts,joins=joins,faults=faults,
        legs=legs,front_selection=t.count('raphael-front: selected sensor=2'),reservation_deferred=t.count('P1front: reserved sensor=2 deferred=1'),
        user_took_over='p1ui-owner: physical input' in t,pool_shared='shared=1' in t and 'raphael-front: persistent session enabled pool=' in t)
def raw_files(run):
    files=sorted(run.glob('live-*.log'),key=lambda f:int(f.stem[5:]))
    guard=run/'before-stop.log'
    # The monitor can publish its final guard fetch again as live-N.log.
    # Keep one copy only when both raw captures match byte-for-byte.
    if guard.is_file() and files and guard.stat().st_mtime_ns<=files[-1].stat().st_mtime_ns:
        check(guard.resolve()==guard and all(f.resolve()==f for f in files) and
              files[-1].read_bytes()==guard.read_bytes() and
              files[-1].stat().st_mtime_ns<(run/'kernel.log').stat().st_mtime_ns,'changed shutdown guard')
    else:files=link.reads(run,run)
    return files

def record(n):
    report=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    run=PRIVATE/'runs'/report['run'];saved=P/f'out/validated/ios-{n}'
    tx=unpack_xnup((run/'ios.xnup').read_bytes());cmd=tx['cmdline'].rstrip(b'\0').split()
    check(report['manual_return_verified'] and report['complete_final_log'] and report['returned_store']['installed_slot_verified']
          and report['installed_source']['data']=='ram' and not report['kernel_panic_in_received_log'] and
          all(cmd.count(k)==1 for k in (b'ufs_write=0',b'p1_ui_guard=1',b'cam_front_session=1',b'cam_session=1',b'cam=5')) and
          tx['ramdisk']==(saved/'root-camfront.apfs').read_bytes() and tx['kernel']==(saved/'kernel.macho').read_bytes()
          and (run/'front-preview').is_file() and not any(v.startswith((b'cam_hall=',b'p1_bus=',b'loader_return_after=')) for v in cmd),
          'unverified preview deployment or shutdown')
    files=raw_files(run)
    parts=list(cam.sequences(files))
    doc=dict(trial=n,run=run.name,reads=len(files),spans=[len(x) for x in parts],
        span_sha256=[hashlib.sha256(x).hexdigest() for x in parts],kernel_sha256=report['kernel_sha256'],root_sha256=report['root_sha256'],
        kernel_log_sha256=digest(run/'kernel.log'),observations=[analyse(v.decode('utf8','replace').replace('\r',''),
            b'p1front: reference=local' in tx['kernel'],b'camera-s5k3t2.isp' in tx['ramdisk']) for v in parts],
        scope='Camera.app UI, sensor/DMA, position and callbacks only. No photo quality, manual mechanical observation or storage update inferred.')
    doc['passed']=len(parts)==1 and doc['observations'][0]['passed']
    write_json(ROOT/f'evidence/p1/front-preview-{n}.json',doc)
    return doc

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('trial',type=int)
    doc=record(ap.parse_args().trial)
    for v in doc['observations']:
        print('passed',doc['passed'],'spans',doc['spans'],'AV',v['devices'],'graphs',v['graph_order'],'shown',v['presented_samples'],
              'faults',v['faults'],'legs',[(l['leg'],l.get('fault_name'),l['passed']) for l in v['legs']])
