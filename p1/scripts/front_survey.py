"""Reconstruct the USB Hall survey and bind a separate RAM-only parked reference.

Only the physically confirmed, stationary section of trial 139 can supply a
reference.  The observed mean is independent of the ten factory rows.  A
subsequent, disjoint segment checks it.  No raw axes in project reports.
"""
import argparse,hashlib,json,math,os,re,statistics,struct,zlib
from pathlib import Path
from snapshot import PRIVATE,ROOT,check
from store_recovery import write_json
import field_link as link,hall_replay as oem,lift_inputs as lift
from pack_ram import P,unpack_xnup
from ios_images import digest

TRIAL=139
RUN='20261220T103400Z'
KERNEL='4a249855d419b71b5093ae1f410b461f8ba8803439727f6ca608ac39f9e49fd6'
IMAGE='96b06658146c69e40ac64ae306b9c073f10a78c20abbd7ae05fefa667abbbbfb'
OBS=PRIVATE/'observations'/str(TRIAL)
REPORT=ROOT/f'evidence/p1/front-survey-{TRIAL}.json'
INITIAL=re.compile(r'^p1hall-private: index=(\d+) ms=(\d+) xyz=(-?\d+),(-?\d+),(-?\d+)$',re.M)
SAMPLE=re.compile(r'^P1rest-private: group=(\d+) i=(\d+) t=(\d+) xyz=(-?\d+),(-?\d+),(-?\d+)$',re.M)
END=re.compile(r'^P1rest: group=(\d+) start=(\d+) n=8 down=1 clean=1 valid=1 motor=0$',re.M)
WIA='p1hall: WIA rc=0 match=1'
ENABLED='P1rest: enabled groups=48 samples=8 motor=0'
FIT=range(26,38)
CHECK=range(38,49)

def sequence(rows):
    check(len(rows)==8 and [r[0] for r in rows]==list(range(8)) and rows[0][1]<=15 and
          rows[-1][1]<=115 and all(5<=b[1]-a[1]<=16 for a,b in zip(rows,rows[1:])) and
          all(len(x)==5 and any(x[2:]) and all(-32768<=v<=32767 for v in x[2:]) for x in rows)
          and len({x[2:] for x in rows})>=2,'invalid Hall sequence, clock or data')
    return [r[2:] for r in rows]

def parse(t,complete=True):
    check(t.count(ENABLED)==1 and t.count('p1hall: stage=3 ready=1 restore=1 motor=0')==1 and
          t.count('p1hall: conversions=1 powerdown=1')==1 and
          t.count('raphael-front: shot-test=1 motor-requested=0 motor-ready=1 raised-sequence=0')==1 and
          all(x not in t for x in ('panic(cpu','p1hall: rejected','p1hall: no fresh','p1pilot:','p1wake:','P1rest: stopped')),
          'failed or mixed Hall profile')
    prefix,tail=t.split(ENABLED)
    check(prefix.count(WIA)==prefix.count('p1hall: WIA')==1 and
          prefix.count('p1hall-private:')==t.count('p1hall-private:')==8 and 'P1rest-private:' not in prefix,
          'ambiguous initial observation')
    rows={0:sequence([tuple(map(int,x)) for x in INITIAL.findall(prefix)])}
    pos=0;times=[]
    for m in END.finditer(tail):
        k,clock=map(int,m.groups())
        part=tail[pos:m.start()]
        values=[tuple(map(int,x)) for x in SAMPLE.findall(part)]
        check(k==len(rows)<=48 and (not times or 9900<=clock-times[-1]<=10500) and
              part.count(WIA)==part.count('p1hall: WIA')==1 and
              part.count('P1rest-private:')==8 and 'P1rest:' not in part and
              part.index(WIA)<part.index('P1rest-private:') and all(v[0]==k for v in values),
              'broken, missing or out-of-order watch group')
        rows[k]=sequence([x[1:] for x in values]);times.append(clock);pos=m.end()
    check(times and 'P1rest:' not in tail[pos:],'incomplete group summary')
    if complete:
        check(len(times)==48 and 'P1rest-private:' not in tail[pos:] and 'p1hall: WIA' not in tail[pos:]
              and t.count('P1rest-private:')==384 and t.count(WIA)==49,'incomplete private observations')
    return rows,times

def d2(a,b):return sum((x-y)**2 for x,y in zip(a,b))
def centre(samples):return tuple(round(statistics.mean(v)) for v in zip(*samples))
def locate(table,v):
    best=min(range(10),key=lambda i:d2(v,table[i]))
    choices=[]
    for i,(a,b) in enumerate(zip(table,table[1:])):
        den=d2(a,b)
        dot=sum((x-y)*(z-y) for x,y,z in zip(v,a,b))
        t=max(0,min(1024,(1024*dot+den//2)//den))
        err=sum(((x-y)*1024-(z-y)*t)**2 for x,y,z in zip(v,a,b))
        choices.append(((err+524288)//1048576,1024*i+t))
    err,q=min(choices)
    return best,err,q

def analyse(rows,full=True):
    base=lift.packet()
    points=list(struct.iter_unpack('<3h',base[8:-4]));table=points[:10];old=points[10]
    gap=min(d2(x,y) for i,x in enumerate(table) for y in table[:i])
    check(gap>0,'duplicate factory position')
    def values(groups):return [v for i in groups for v in rows[i]]
    def fraction(d):return round(math.sqrt(d/gap),5)
    def stats(vs,ref):
        loc=[locate(table,v) for v in vs]
        qs=[p[2] for p in loc];mid=centre(vs)
        return dict(samples=len(vs),nearest_zero=sum(i==0 for i,e,q in loc),
             valid=sum(16*e<=9*gap for i,e,q in loc),
             negative_z=sum(v[2]<0 for v in vs),q10_range=[min(qs),max(qs)],q10_mean=round(statistics.mean(qs),2),
             mean_to_factory_zero_over_gap=fraction(d2(mid,table[0])),
             mean_to_cold_over_gap=fraction(d2(mid,old)),strict_cold_hits=sum(16*d2(v,old)<gap and v[2]<0 for v in vs),
             maximum_to_mean_over_gap=fraction(max(d2(v,mid) for v in vs)),
             maximum_to_reference_over_gap=fraction(max(d2(v,ref) for v in vs)))
    windows={'initial':stats(rows[0],old),'early':stats(values(range(1,9)),old),
             'transition':stats(values(range(9,11)),old),'after_move':stats(values(range(13,min(26,len(rows)))),old)}
    if not full:return windows,None
    fit=values(FIT);held=values(CHECK);home=centre(fit)
    windows.update(fit=stats(fit,home),holdout=stats(held,home))
    check(16*d2(home,table[0])<9*gap and all(d2(home,p)>gap for p in table[2:]) and
          all(v[2]<0 and 1024*d2(v,home)<gap and 16*d2(v,table[0])<9*gap for v in fit+held),
          'physically confirmed reference or holdout outside allowed cluster')
    for k in ('fit','holdout'):
        x=windows[k];a,b=x['q10_range']
        check(x['nearest_zero']==x['samples']==x['valid'] and 256<=a<=b<=768 and b-a<=32,
              'ambiguous home interval')
    uc=oem.engine()
    models=[oem.Replay(uc,name,table) for name in oem.OBJECTS]
    for k,vs in [('fit',fit),('holdout',held)]:
        decisions=[]
        for v in vs:
            def compare(kind,idx,reference):
                ref=oem.expected(table,kind,idx,v,reference)
                check(all(m.run(kind,idx,v,reference)==ref for m in models),'OEM comparison differs')
                return ref
            decisions.append((compare('bottom',0,table[0]),compare('top',9,table[0]),
                              compare('position',0,home),compare('position',0,table[0])))
        windows[k]['oem']=dict(bottom=sum(b[0]==0 for b,t,p,q in decisions),
            fallback=sum(b==(0,4) for b,t,p,q in decisions),top=sum(t[0]==0 for b,t,p,q in decisions),
            position_zero_with_reference=sum(p[0]==0 for b,t,p,q in decisions),
            position_zero_unshifted=sum(q[0]==0 for b,t,p,q in decisions))
        check(all(p[0]==0 and b[0]==0 for b,t,p,q in decisions),'OEM reference disagrees')
    payload=base[:68]+struct.pack('<3h',*home)
    out=payload+struct.pack('<I',zlib.crc32(payload))
    check(len(out)==78 and out[:68]==base[:68] and out!=base,'factory or reference drift')
    return windows,out

def read(complete=True):
    run=PRIVATE/'runs'/RUN
    saved=P/'out/validated/ios-139'
    bits=unpack_xnup((run/'ios.xnup').read_bytes())
    args=bits['cmdline'].rstrip(b'\0').split()
    check(digest(saved/'kernel.macho')==KERNEL and digest(saved/'root-audio.apfs')==IMAGE and
          bits['kernel']==(saved/'kernel.macho').read_bytes() and bits['ramdisk']==(saved/'root-audio.apfs').read_bytes() and
          all(args.count(x)==1 for x in (b'p1_hobs=1',b'cam_front_motor=0',b'cam_hall=3',b'ufs_write=0',b'p1_join=1'))
          and len(args)==len({x.split(b'=')[0] for x in args}),'unexpected diagnostic profile')
    files=link.reads(OBS/'log',run)
    check(all((run/p.name).samefile(p) for p in files),'unbound USB reads')
    text,c=link.continuous(files)
    check(c['entire_live_history'],'missing part of Hall survey')
    groups,times=parse(text,complete)
    if complete:
        facts=json.loads((ROOT/'evidence/p1/ios-139.json').read_bytes())
        h=facts['hall']
        check(facts['run']==RUN and facts['kernel_sha256']==KERNEL and facts['root_sha256']==IMAGE and
              facts['manual_return_verified'] and facts['returned_store']['installed_slot_verified'] and
              facts['installed_source']['data']=='ram' and not facts['kernel_panic_in_received_log'] and
              facts['front_id_3142_match'] and h['restored'] and h['valid_sequence'] and h['powerdown'] and
              not h['motor_command'] and h['level']==3,'incomplete trial or wrong device data')
    results,out=analyse(groups,complete)
    return dict(trial=TRIAL,run=RUN,coverage=c,kernel_sha256=KERNEL,root_sha256=IMAGE,groups=len(times),
                samples=sum(map(len,groups.values())),wia_matches=1+len(times),all_powered_down_and_restored=True,
                motor_command=False,period_ms=[min(b-a for a,b in zip(times,times[1:])),max(b-a for a,b in zip(times,times[1:]))],
                windows=results,fit_groups=[FIT.start,FIT.stop-1],validation_groups=[CHECK.start,CHECK.stop-1],
                provenance='Operator confirmed retracted, unobstructed, away from computer and magnets in this trial. No causality inferred.',
                scope='Only the RAM diagnostic reference changes. Original factory table and cold reference unchanged. No physical travel measured.',
                factory_changed=False,reference_validated=complete),out

def packet():
    data,out=read()
    check(json.loads(REPORT.read_bytes())==data,'survey evidence changed')
    return out

if __name__=='__main__':
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--live',action='store_true')
    args=p.parse_args()
    record,out=read(not args.live)
    if not args.live:write_json(REPORT,record)
    print(record['groups'],record['samples'],record['period_ms'])
    for k,v in record['windows'].items():print(k,v)
