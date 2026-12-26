"""Replay manual front camera sessions, separately from the automated three-stream test.
A gap is reported, never interpolated. Repeated motor records must agree exactly.
"""
import argparse,hashlib,json,os,re
from snapshot import PRIVATE,ROOT,check
from store_recovery import write_json
from ios_images import digest
from pack_ram import P,unpack_xnup
import front_device as f,camera_cycles as cam

GRAPH=re.compile(r'^hakios: camera: P1front: graph sensor=([12])$',re.M)
JOIN=re.compile(r'^hakios: camera: Raphael stream stop complete: ([0-9.]+) ms, worker-joined=1 id=(\d+)$',re.M)
SIZE={(1504,1128):6580,(1920,1080):8040}
def sections(t):
    marks=list(GRAPH.finditer(t))
    for i,m in enumerate(marks):
        if m[1]!='2':continue
        b=t[m.start():marks[i+1].start() if i+1<len(marks) else len(t)]
        end=JOIN.search(b)
        if end:b=b[:end.end()]+'\n'
        yield b

def front_stream(b):
    up=[int(m[1]) for m in f.MOTOR.finditer(b) if m[2]=='0']
    down=[int(m[1]) for m in f.MOTOR.finditer(b) if m[2]=='1']
    vector=re.findall(r'^hakios: camera: Raphael preview SIMD: width=(\d+) height=(\d+) ready=([01])$',b,re.M)
    started=re.findall(r'^hakios: camera: Raphael stream start accepted: id=(\d+) graph=1$',b,re.M)
    ends=JOIN.findall(b);frames=[list(map(int,row[1:])) for row in f.FRAMES.findall(b) if row[0]=='front']
    phase='partial'
    out=dict(up=up,down=down,phase=phase,passed=False)
    if not ends or len(started)!=1 or len(ends)!=1 or ends[0][1]!=started[0]:return out
    out.update(worker=int(started[0]),join_ms=float(ends[0][0]))
    if len(up)!=1 or up!=down:return out
    if not frames and 'stream: stop (0 frames, 0 pictures given)' in b and not f.PLANE.search(b):
        out.update(phase='cancelled_before_first_frame')
        return out
    if len(frames)!=1 or len(vector)!=1:return out
    w,h,simd=map(int,vector[0]);sid,ok,stopped,clean,completed,delivered,elapsed=frames[0]
    count=SIZE.get((w,h))
    rate=f.graph_rates(b)
    planes=[tuple(map(int,v)) for v in f.PLANE.findall(b)]
    opened=b.find('raphael-front: session=%d start=1 '%sid)
    close=b.find('raphael-front: session=%d end ok=1 stopped=1 cleanup=1'%sid)
    visible=[int(v[0]) for v in f.VIEW.findall(b[max(0,opened):max(0,close)]) if v[1:4]==('1','0','1')]
    seq=['P1front: graph sensor=2','p1front: cycle=%d leg=0 '%up[0],'S5K3T2 real ID result=0 bytes=3142',
         'raphael-front: session=%d start=1 '%sid,f.TUNED,'Raphael preview SIMD:',
         'stream: stop (','raphael-front: session=%d end ok=1 stopped=1 cleanup=1'%sid,
         'front ID probe MATCHED; restore verified','raphael-front: persistent drain=1',
         'p1front: cycle=%d leg=1 '%up[0],'Raphael stream stop complete:']
    at=0
    for key in seq:
        at=b.find(key,at)
        if at<0:break
        at+=len(key)
    good=bool(at>=0 and count and simd and b.count(f.TUNED)==1 and len(rate)==1 and
        1<rate[0]['callbacks']<=delivered<=completed and clean==stopped==ok==1 and
        visible and all(x<y for x,y in zip(visible,visible[1:])) and
        len(planes)>=2 and len(planes)==b.count('P1front: nv12 seq=') and
        f.PLANE.findall(b[opened:close])==f.PLANE.findall(b) and
        all(a[0]<z[0] for a,z in zip(planes,planes[1:])) and
        all(n==count and 0<=lo<=mean<=hi<=255 and 0<=u<=255 and 0<=v<=255 and cache==shade==1
            for k,n,lo,mean,hi,u,v,cache,shade in planes))
    out.update(phase='closed',passed=good,session=sid,format=[w,h],simd=simd,completed=completed,delivered=delivered,
        elapsed_ms=elapsed,shown=len(visible),plane_checks=len(planes),rate=rate,
        still_output_callbacks=len(re.findall(r'^hakios: camera: Raphael delivery exit: frame=\d+ output=StillImage callback=',b,re.M)))
    return out
def inspect(parts):
    legs={};streams=[];incidents=[];tails=[]
    for idx,block in enumerate(parts):
        t=block.decode('utf8','replace').replace('\r','')
        for row in f.motor(t):
            key=row['cycle'],row['leg']
            if key in legs:check(legs[key]==row,'conflicting repeated travel result')
            legs[key]=row
        for sec in sections(t):
            row=front_stream(sec);row['span']=idx
            streams.append(row)
        for m in re.finditer(cam.MEDIA_CRASH,t):
            line=t[t.rfind('\n',0,m.start())+1:t.find('\n',m.end())]
            end=t.rfind('p1camui: end ',0,m.start())
            last=t.rfind('worker-joined=1 id=',0,m.start())
            incidents.append(dict(span=idx,trap='SIGTRAP' in line,
                after_foreground_end=0<=last<end<m.start(),
                restarted='Successfully spawned mediaserverd' in t[m.end():],
                zero_length_metadata_jpeg_after='Could not write 0 length JPG to /var/mobile/Media/PhotoData/Metadata/' in t[m.end():]))
        pre=GRAPH.split(t,1)[0]
        for m in re.finditer(r'^hakios: camera: stream: stop \(\d+ frames, (\d+) pictures given\)$',pre,re.M):
            prefix=pre[:pre.find('Raphael stream stop complete:',m.end())]
            frames=f.FRAMES.findall(prefix)
            if len(frames)==1 and frames[0][0]=='front' and frames[0][2:5]==('1','1','1'):
                rate=cam.callbacks(prefix,int(m[1]))
                if rate['callback_count_verified'] and rate['gap_statistics_verified']:
                    tails.append(dict(span=idx,session=int(frames[0][1]),final_rate=rate))
    cycles=max((k[0] for k in legs),default=0)
    complete=bool(cycles and sorted(legs)==[(i,j) for i in range(1,cycles+1) for j in (0,1)] and
        all(row['passed'] for row in legs.values()))
    return dict(complete_mechanical_pairs=complete,cycles=cycles,segments=len(parts),
        uninterrupted_log=len(parts)==1,streams=streams,partial_stream_endings=tails,media_incidents=incidents,
        shutter_requests_by_span=[x.count(b'a photograph asked for StillImageCaptureNow') for x in parts],
        recording_flags_by_span=[x.count(b'VideoRecordingInProgress =') for x in parts],
        legs=[dict(cycle=i,leg=j,passed=row['passed'],time_us=row.get('control',{}).get('duration_us'),
                   samples=row.get('projections_verified'),power_off=row.get('control',{}).get('off'),
                   after_zero=row.get('after',{}).get('zero'),after_top=row.get('after',{}).get('top')) for (i,j),row in sorted(legs.items())],
        capture_file_verified=False,stability_accepted=False if incidents or len(parts)!=1 else None)
def collect(n):
    e=f.record(n)
    d=PRIVATE/'runs'/e['run']
    source=PRIVATE/'observations'/str(n)/'log'
    files=sorted((source if source.is_dir() else d).glob('live-*.log'),key=lambda p:int(p.stem[5:]))
    check(files and all(x.resolve()==x and x.is_file() and not x.stat().st_mode&0o077 and
        (not (d/x.name).exists() or (d/x.name).samefile(x)) for x in files),'unverified input')
    check((d/files[0].name).samefile(files[0]) and (d/files[-1].name).samefile(files[-1]),'different run')
    parts=list(cam.sequences(files));r=inspect(parts)
    r.update(trial=n,run=e['run'],kernel_sha256=e['kernel_sha256'],root_sha256=e['root_sha256'],
        strict_automatic_test=e['passed'],reads=len(files),spans=[len(b) for b in parts],
        span_sha256=[hashlib.sha256(x).hexdigest() for x in parts],
        limits=['Disjoint USB spans may overlap or omit events. Repeated legs require identical parsed motion and timing.',
                'Visible preview and still callbacks do not establish photo or video file durability.'])
    write_json(ROOT/f'evidence/p1/front-interactive-{n}.json',r)
    return r
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('trial',type=int)
    r=collect(ap.parse_args().trial)
    print(r['cycles'],r['complete_mechanical_pairs'],r['media_incidents'])
    print([(s['up'],s['phase'],s['passed'],s.get('shown'),s.get('plane_checks')) for s in r['streams']])
