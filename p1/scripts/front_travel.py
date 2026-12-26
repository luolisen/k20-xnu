"""Independent, non-imaging analysis of OEM motion and S5K3T2 lifecycle."""
import re,struct,json,math,statistics,sys
from snapshot import check,ROOT,PRIVATE
from store_recovery import write_json
from ios_images import digest
from pack_ram import P,unpack_xnup
import front_survey as survey,oem_lift as oem

CTRL=re.compile(r'^p1travel: leg=([01]) command=([01]) pwm=([01]) edges=(\d+) power=(\d+) wake=(\d+) phase=(\d+),(\d+),(\d+) us=(\d+) cutoff=([01]) limit=([01]) off=([01]) low=([01])$',re.M)
POS=re.compile(r'^p1travel: leg=([01]) samples=(\d+) valid=(\d+) best=(\d+) last=(\d+) after=(\d+) span=(\d+) endpoint=([01]) post=(\d+) restored=([01]) fault=(\d+)$',re.M)
SUMMARY=re.compile(r'^p1travel: ready=([01]) pre=(\d+) span=(\d+) top=([01]) shot=([01]) retain=([01]) park=([01]) release=([01]) ok=([01])$',re.M)
SAMPLE=re.compile(r'^p1travel-private: leg=([01]) i=(\d+) us=(\d+) xyz=(-?\d+),(-?\d+),(-?\d+) q=(\d+)$',re.M)
GROUP=re.compile(r'^p1travel-private: group=([0-3]) i=(\d+) xyz=(-?\d+),(-?\d+),(-?\d+)$',re.M)
BASE=re.compile(r'^p1travel-private: parked=(-?\d+),(-?\d+),(-?\d+)$',re.M)
END=re.compile(r'^p1hall: stage=12 ready=([01]) restore=([01]) motor=([01])$',re.M)
FAULTS='ok setup gates power step sensor timing field direction stall limit timeout cancel release endpoint'.split()

def receive(rx,t):
    return sorted(set(tuple(map(int,m)) for m in rx.findall(t)))
def unambiguous(t,patterns):
    # Use a single final log. Do not de-duplicate or reorder its samples.
    return all([tuple(map(int,m)) for m in rx.findall(t)]==receive(rx,t) for rx in patterns)

def mean(v):
    return tuple(int((sum(x)+(len(v)//2 if sum(x)>=0 else -len(v)//2))/len(v)) for x in zip(*v))
def fields(rx,names,t):
    return [dict(zip(names.split(),row,strict=True)) for row in receive(rx,t)]

def analyse(t):
    wave=oem.waveform(t)
    ctrl=fields(CTRL,'leg command pwm edges power_us wake_us first_us high_us brake_us duration_us cutoff early_limit off low',t)
    pos=fields(POS,'leg samples valid best_q10 last_q10 after span endpoint post_q10 restored fault',t)
    status=fields(SUMMARY,'ready pre span top shot retain park release ok',t)
    ends=receive(END,t)
    if not (len(status)==len(ends)==1 and [v['leg'] for v in ctrl]==[v['leg'] for v in pos]==[0,1]):
        return dict(complete=False,passed=False,motor_command=None,waveform=wave)
    summary=status[0]
    commanded=any(v['command'] for v in ctrl)
    report=dict(complete=True,motor_command=commanded,waveform=wave,summary=summary,passed=False,
        command_matches=bool(ends[0]==(summary['ok'],summary['release'],int(commanded))))
    base=receive(BASE,t);rests=receive(GROUP,t);moves=receive(SAMPLE,t)
    table=list(struct.iter_unpack('<3h',survey.packet()[8:-4]))
    original=table[10];table=table[:10]
    gap=min(survey.d2(x,y) for i,x in enumerate(table) for y in table[:i])
    groups=[[v[2:] for v in rests if v[0]==j] for j in range(4)]
    report['stationary_counts']=[len(v) for v in groups]
    valid_base=bool(len(base)==1 and len(groups[0])==32 and mean(groups[0])==base[0] and
        all(256*survey.d2(x,original)<gap and x[2]<0 and any(x) for x in groups[0]))
    report['independent_rest']=valid_base
    legs=[]
    for c,r in zip(ctrl,pos):
        j=c['leg']; f=r['fault'];rows=[v for v in moves if v[0]==j]
        q=[z[-1] for z in rows];when=[v[2] for v in rows]
        outcome=dict(**c,**{k:v for k,v in r.items() if k!='leg'},reason=FAULTS[f] if f<len(FAULTS) else 'unknown')
        outcome['sample_range_q10']=[min(q),max(q)] if q else []
        outcome['peak_gap_us']=max([0]+[b-a for a,b in zip([0]+when,when)])
        outcome['ordered']=[v[1] for v in rows]==list(range(r['samples'])) and all(4500<=b-a<=18000 for a,b in zip(when,when[1:]))
        legs.append(outcome)
    report['legs']=legs
    if not valid_base:return report
    rest=base[0]
    def point(v):
        shifted=[x-y+z for x,y,z in zip(v,rest,table[0])]
        a,e,q=survey.locate(table,shifted)
        good=16*e<=9*gap and any(v) and all(-32768<=x<=32767 for x in shifted)
        home=good and v[2]<0 and a==0 and q<224 and 16*survey.d2(v,rest)<gap and max(abs(x-y) for x,y in zip(v,rest))<510
        top=good and v[2]>0 and a>=8 and q>=8192 and all(abs(x-y)<z for x,y,z in zip(v,table[8],(3000,6000,3000)))
        return q,bool(good),bool(top),bool(home)
    factory='p1return: factory-low=1 resume=0' in t
    def project(v,j):
        if j and factory:
            from front_return import point as lower
            q,valid,home,raw=lower(table,rest,gap,v)
            if raw:return q,valid,False,home
        return point(v)
    for j,outcome in enumerate(legs):
        rows=[v for v in moves if v[0]==j];points=[project(v[3:-1],j) for v in rows]
        outcome['projection_matches']=sum(p[1] and p[0]==v[-1] for v,p in zip(rows,points))
        outcome['position_bands']=sorted(set(p[0]//1024 for p in points if p[1]))
        outcome['checkpoints']=[dict(us=v[2],q10=p[0],in_curve=p[1]) for v,p in zip(rows,points)]
    pairs=[]
    for j,samples in enumerate(groups):
        vs=[project(v,j==3) for v in samples]
        pairs.append(dict(group=j,samples=len(vs),valid=sum(p[1] for p in vs),
            top=sum(p[2] for p in vs),home=sum(p[3] for p in vs),
            mean_q10=round(statistics.mean(p[0] for p in vs),2) if vs else None,
            max_distance_from_park_over_gap=round(math.sqrt(max(survey.d2(v,rest) for v in samples)/gap),4) if vs else None))
    report['unpowered']=pairs
    def validate_leg(c):
        j=c['leg'];rows=[r for r in moves if r[0]==j]
        q=[r[-1] for r in rows]
        end=825000 if j else 820000
        brake=end-50000
        if not q or not c['ordered'] or len(q)!=c['projection_matches'] or len(q)!=c['valid']:return False
        after=[project(v,j)[0] for v in groups[2*j+1]]
        if len(after)!=8:return False
        best=legs[0]['post_q10'] if j else 0
        for x in q:
            if (x-best if j else best-x)>144:return False
            best=min(x,best) if j else max(x,best)
        return bool(all(c[k]==1 for k in ('command','pwm','off','low','restored','endpoint')) and
            c['edges']==3 and not c['fault'] and not c['cutoff'] and not c['early_limit'] and
            all(1000<=c[k]<=1600 for k in ('power_us','wake_us')) and 0<c['first_us']<=5000 and
            50000<=c['high_us']<=53000 and brake<=c['brake_us']<=brake+3000 and
            end<=c['duration_us']<=end+2500 and 0<=c['duration_us']-rows[-1][2]<=18000 and
            c['after']==8 and c['span']==max(after)-min(after)<=24 and c['post_q10']==(sum(after)+4)//8 and
            0<rows[0][2]<=18000 and c['best_q10']==best and c['last_q10']==q[-1] and
            all(abs(a-b)<=1024 for a,b in zip(q,q[1:])) and len(c['position_bands'])>=9)
    report['passed']=bool(report['command_matches'] and wave['passed'] and
        unambiguous(t,(BASE,GROUP,SAMPLE,CTRL,POS,SUMMARY,END,oem.STAGES,oem.GATES)) and
        summary['pre']==32 and summary['span']<=24 and not summary['retain'] and
        all(summary[k]==1 for k in ('ready','top','shot','park','release','ok')) and
        [v[:2] for v in rests]==[(j,i) for j,n in enumerate((32,8,8,8)) for i in range(n)] and
        all(len(set(group))>1 for group in groups) and
        all(v['valid']==v['samples']==v['top' if j in (1,2) else 'home'] for j,v in enumerate(pairs)) and
        all(validate_leg(c) for c in legs) and
        len(re.findall(r'^raphael-camera: S5K3T2 real ID result=0 bytes=3142 attempts=\d+ MATCH$',t,re.M))==1 and
        t.count('S5K3T2 OEM mode1 verified 2592x1940 DPHY4; stream off')==1 and
        t.count('raphael-front: capture frames=8 exposure-readback=1 ')==1 and
        len(re.findall(r'^raphael-front: real RAW DMA CANDIDATE .* completed=8 changed=[1-9]\d* zeros=\d+ varied-rows=1940 written-rows=1940 content-retry=0 sensor-off=1 paths=1 SMMU=1 bridges=1; export frames=1$',t,re.M))==1 and
        t.count('raphael-front: bounded shot=1 sensor-off=1 receiver-clean=1')==1 and
        t.count('front ID probe MATCHED; restore verified')==1 and
        not any(x in t for x in ('panic(cpu','p1pilot:','p1hall: rejected','p1return: factory-low=1 resume=1')))
    return report
