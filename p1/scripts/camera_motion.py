"""Compare rear lens commands, reported DMA completions and the first three reads.
Read only recorded timings. Position feedback is electrical, not optical.
"""
import argparse,json,re,statistics
from snapshot import ROOT,PRIVATE,check
from store_recovery import write_json
import camera_cycles as cam,camera_liveness as live
from pack_ram import P
from ios_images import digest

RAMP=re.compile(r'raphael-af: ramp session=(\d+) from=(\d+) to=(\d+) steps=(\d+) begin=(\d+) end=(\d+) ms=(\d+) longest=(\d+) ok=([01])\b')
MOVE=re.compile(r'raphael-af: session=(\d+) move target=(\d+) actual=(\d+) success=([01]) effective-frame=(\d+)\b')
READ=re.compile(r'raphael-camera: read phases seq=(\d+) wait=(\d+) cache=(\d+) content=(\d+) copy=(\d+) ms\b')
WARM=re.compile(r'Raphael focus warm start: parked=(\d+) last-focused=(\d+);')
PARK=re.compile(r'raphael-af: end parked=(\d+) power/pin-restore=(\d+) last-dac=(\d+)')
VALIDATE=re.compile(r'Raphael focus warm position (validated|needs fresh local search): DAC=(\d+)')

def cycle(t,row,sliced):
    if not live.single(t,row):return None
    sid=row['session']
    text=t.split(live.BEGIN+str(row['cycle']),1)[1].split('argv[1] = K20-P1-camera-',1)[0]
    block=text.split(f'raphael-camera: session={sid} start=1,',1)[1].split(
        f'raphael-camera: session={sid} end ok=1',1)[0]
    warm=WARM.findall(block)
    checks=VALIDATE.findall(block)
    check(len(warm)==len(checks)==1 and PARK.findall(block)==[('1','1','0')],'unverified preposition or park')
    parked,goal=map(int,warm[0])
    check(parked==180 and parked<goal<=579 and int(checks[0][1])==goal,'unexpected warm start')
    motor=[tuple(map(int,m)) for m in MOVE.findall(block)]
    check(motor and motor[0][1]==goal and all(session==sid and 180<=target==actual<=579 and ok and index>2
          for session,target,actual,ok,index in motor) and
          all(b[4]-a[4]>=2 for a,b in zip(motor,motor[1:])),'bad DAC readback or effective frame')
    moves=[];prev=parked
    for _,target,_,_,eff in motor:
        steps=(abs(target-prev)+31)//32
        if steps>2:moves.append((prev,target,steps,eff))
        prev=target
    ramps=[tuple(map(int,v)) for v in RAMP.findall(block)]
    check(len(ramps)==block.count('raphael-af: ramp ') and
          (len(ramps)==len(moves) if sliced else not ramps),'unaccounted long ramps')
    for ramp,move in zip(ramps,moves):
        session,origin,target,steps,a,b,duration,longest,ok=ramp
        check((origin,target,steps,b+2)==move and 3<=steps<=13 and sid==session and
              ok==1 and 0<a<=b<row['dma_completed'] and 0<longest<=duration,'bad ramp timing')
    reads=[tuple(map(int,m)) for m in READ.findall(block)[:3]]
    check(len(reads)==3 and all(b[0]-a[0]==1 for a,b in zip(reads,reads[1:])),'incomplete first reads')
    for i,(seq,*_) in enumerate(reads,1):
        check(block.count(f'raphael-camera: session read={i} seq={seq} ')==1,'unmatched driver read')
    check(block.index('raphael-camera: session read=1 ')<WARM.search(block).start()<
          MOVE.search(block).start()<VALIDATE.search(block).start() and
          block.rfind('raphael-af: end parked=')>block.rfind(' move target='),'bad stream order')
    third=reads[2]
    out=dict(cycle=row['cycle'],session=sid,initial_dac=parked,target=goal,effective_frame=motor[0][-1],
        warm_position_accepted=checks[0][0]=='validated',moves=len(motor),long_moves=len(moves),
        first_three_wait_ms=[r[1] for r in reads],third_read_work_ms=sum(third[2:]),
        third_read_before_move_complete=block.index('raphael-camera: session read=3 ')<MOVE.search(block).start(),
        max_callback_ms=row['max_gap_ms'],preview_hz=row['callback_fps'],verified_park=True)
    if ramps:
        a=ramps[0]
        out.update(steps=a[3],dma_during_move=a[5]-a[4],warm_move_ms=a[6],longest_step_ms=a[7])
    return out

def read(n):
    doc=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    d=PRIVATE/'runs'/doc['run'];t=P/f'out/validated/ios-{n}'
    kernel=t/'kernel.macho';image=t/'root-camcycle.apfs'
    check(doc['manual_return_verified'] and doc['returned_store']['installed_slot_verified'] and
          not doc['timer_configured'] and
          digest(kernel)==doc['kernel_sha256'] and digest(image)==doc['root_sha256'],'wrong inputs or return')
    sliced=b'raphael-af: ramp session=' in kernel.read_bytes()
    recorded=cam.evidence(d)
    check(recorded==doc['camera_cycles'] and recorded['all_cycles_verified'] and
          recorded['auxiliary_sessions_closed'] and recorded['gap_statistics_complete'] and
          not recorded['saved_framebuffers'],'unverified stream')
    chunks=[b.decode('utf8','replace').replace('\r','') for b in
            cam.sequences(sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:])))]
    result=[]
    for row in recorded['cycles']:
        matches=[v for text in chunks if (v:=cycle(text,row,sliced))]
        check(matches and all(v==matches[0] for v in matches),'incomplete or ambiguous motion')
        result.append(matches[0])
    waits=[v['first_three_wait_ms'][2] for v in result]
    return dict(trial=n,run=d.name,package=doc['installed_source']['package'],root_sha256=doc['root_sha256'],
          kernel_sha256=doc['kernel_sha256'],interleaved=sliced,cycles=result,
          third_read_wait_median_ms=statistics.median(waits),third_read_wait_max_ms=max(waits))

def compare(a,b):
    old,new=read(a),read(b)
    check(old['package']==new['package'] and old['root_sha256']==new['root_sha256'] and
          old['kernel_sha256']!=new['kernel_sha256'] and not old['interleaved'] and new['interleaved'],
          'different preview inputs or no kernel change')
    report=dict(baseline=old,trial=new,third_read_wait_change_ms=new['third_read_wait_median_ms']-old['third_read_wait_median_ms'],
            optical_quality_measured=False,scene_images=False)
    write_json(ROOT/f'evidence/p1/camera-motion-{a}-{b}.json',report)
    return report
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('baseline',type=int);ap.add_argument('trial',type=int);a=ap.parse_args()
    d=compare(a.baseline,a.trial)
    for k in ('baseline','trial'):
        print(k,[(v['target'],v['first_three_wait_ms'],v.get('dma_during_move'),v.get('longest_step_ms')) for v in d[k]['cycles']])
