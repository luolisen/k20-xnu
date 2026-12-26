"""Verify passive front-camera pressure observation against measured motor legs.
Keep sample coverage, mechanical completion and physical press response separate.
"""
import argparse,hashlib,json,re
from snapshot import ROOT,check
from store_recovery import write_json
import camera_trap as trap,front_interactive as front,front_device as device
SUMMARY=re.compile(r'^P1press: cycle=(\d+) samples=(\d+) top=(\d+) hits=(\d+) other=(\d+) gap_ms=(\d+) elapsed_ms=(\d+) failed=([01]) restored=([01])$',re.M)
EDGES=re.compile(r'^P1press: edges cycle=(\d+) high=(\d+) low=(\d+) reason=(\d+)$',re.M)
def section(b):
    found=SUMMARY.findall(b)
    if len(found)!=1:return dict(verified=False,reason='absent or repeated summary')
    cycle,n,top,hits,other,gap,elapsed,failed,restored=map(int,found[0])
    out=dict(cycle=cycle,samples=n,top=top,hits=hits,other=other,gap_ms=gap,elapsed_ms=elapsed,
             failed=bool(failed),restored=bool(restored),verified=False)
    edges=EDGES.findall(b)
    if len(edges)!=1:return dict(out,reason='missing or repeated edge counters')
    c,high,low,reason=map(int,edges[0])
    out.update(high=high,low=low,edge_failure=reason)
    events=[f'p1front: cycle={cycle} leg=0 setup=1 moved=1 release=1 up=1 fault=0\n',
            f'P1press: observing cycle={cycle} motor=0\n',f'P1press: armed cycle={cycle} top=8 motor=0\n',
            EDGES.search(b)[0],SUMMARY.search(b)[0],'raphael-front: persistent drain=1\n',
            f'p1front: cycle={cycle} leg=1 setup=1 moved=1 release=1 up=0 fault=0\n']
    at=[b.find(x) for x in events]
    stream=device.FRAMES.findall(b)
    ok=len(stream)==1 and stream[0][0]=='front' and stream[0][2:5]==('1','1','1')
    out['verified']=bool(c==cycle and ok and len(device.MOTOR.findall(b))==2 and
        all(b.count(x)==1 for x in events) and min(at)>=0 and at==sorted(at) and
        at[4]<device.FRAMES.search(b).start()<at[5] and n==top+other and top>=8 and
        0<gap<100 and n<=low and high>=n and 0<elapsed<=int(stream[0][-1]) and
        b.count('P1press:')==4 and hits==reason==failed==0 and restored)
    return out
def collect(n):
    x=json.loads((ROOT/f'evidence/p1/front-interactive-{n}.json').read_bytes())
    data=trap.read(x['run'])
    check(x['span_sha256']==[hashlib.sha256(b).hexdigest() for b in data],'different capture history')
    reread=front.inspect(data)
    check(x['legs']==reread['legs'] and x['complete_mechanical_pairs']==reread['complete_mechanical_pairs'],
          'different motor history')
    checks=[]
    for i,part in enumerate(data):
        t=part.decode(errors='replace').replace('\r','')
        for b in front.sections(t):checks.append(dict(section(b),span=i))
    passed=bool(x['complete_mechanical_pairs'] and len(data)==1 and len(checks)==x['cycles'] and
        all(r.get('cycle')==i and r['verified'] for i,r in enumerate(checks,1)) and
        sum(b.count(b'P1press:') for b in data)==4*len(checks) and
        all(v['power_off'] and v['passed'] for v in x['legs']))
    return dict(trial=n,run=x['run'],span_sha256=x['span_sha256'],kernel_sha256=x['kernel_sha256'],
        root_sha256=x['root_sha256'],observations=checks,verified_quiet_coverage=passed,
        complete_mechanical_pairs=x['complete_mechanical_pairs'],physical_press_tested=False,
        limits=['No press requested. A quiet observation does not verify forced retraction.',
                'A gap in USB history prevents complete coverage credit.'])
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('trial',type=int)
    n=ap.parse_args().trial
    r=collect(n);write_json(ROOT/f'evidence/p1/front-watch-{n}.json',r)
    print(n,r['verified_quiet_coverage'],r['observations'])
