"""Desktop-only timing from a single continuous USB log, without images."""
import argparse,json,re,math,statistics
from camera_cycles import sequences
from snapshot import PRIVATE,ROOT,check
from store_recovery import write_json

BEGIN=re.compile(r'p1ui: begin n=(\d+) kind=(\w+) from=(\d+) us=(\d+) duration=(\d+) hold=(\d+)\b')
END=re.compile(r'p1ui: end n=(\d+) to=(\d+) up=(\d+) us=(\d+)\b')
DONE=re.compile(r'p1ui: done verified=([01]) moves=(\d+) us=(\d+)\b')
STATE=re.compile(r'p1ui: state us=(\d+) lock=(-?\d+) cover=(-?\d+) open=(-?\d+) move=(-?\d+) edit=(-?\d+) page=(-?\d+) max=(-?\d+)(?: first=(-?\d+))? ready=(\d+)(?: today=([01]) showing=(-?\d+) leading=(-?\d+)(?: hidden=(-?\d+) fraction=(-?\d+) selected=([01]))?)?\b')
SWAP=re.compile(r'tl: v (\d+) ready (\d+) shown (\d+) done (\d+)\b')
TOUCH=re.compile(r'tl: p ([123]) (\d+) (\d+) (\d+) at (\d+)\b')
COMMIT=re.compile(r'tl: a (\d+) (\d+) (\d+)\b')
TRACE=re.compile(r'p1trace: (\w+) start=(\d+) us=(\d+)\b')
INPUT=re.compile(r'tl: i 1 posted (\d+) read (\d+) sent (\d+)\b')
GEOMETRY={'home':(32768,65207,32768,22937,290,0),'next':(57671,33423,8520,33423,330,0),
          'drag':(58326,33423,22937,33423,700,1200),'swipe':(58326,33423,8520,33423,320,0),
          'back':(7864,33423,57671,33423,340,0)}
for key,base in [('previous','back'),('today','back'),('close','next'),('reopen','drag')]:
    GEOMETRY[key]=GEOMETRY[base]
def contacts(kind):
    """Reconstruct all posted positions from the 8 ms rwtouch drag loop."""
    x0,y0,x1,y1,duration,hold=GEOMETRY[kind]
    # The caller uses two decimal places, except for the initial .995 home Y.
    a,b,c,d=[round(v/65535,3) for v in (x0,y0,x1,y1)]
    result=[(1,0,x0,y0)]
    for at in range(8,duration+8,8):
        p=min(1,at/duration)
        result.append((2,0,int((a+(c-a)*p)*65535+.5),int((b+(d-b)*p)*65535+.5)))
    result.extend([(2,0,x1,y1)]*((hold+99)//100))
    return result+[(3,0,x1,y1)]
PATH=re.compile(r'p1path: at=(\d+) end=(\d+) fraction=(-?\d+) leading=([01]) interactive=([01]) animated=([01])\b')
def trajectory(positions,down,up,motion_end=None):
    # 20F66 sets interactive *and* animated in a normal finger-driven drag.
    pts=[(a,b,p,l,m) for a,b,p,l,i,m in positions if down<=a<=up and i]
    if not pts:return None
    check(all(a<=b for a,b,p,l,m in pts) and all(a[0]<=b[0] for a,b in zip(pts,pts[1:])),
          'out of order overlay updates')
    steps=[b[2]-a[2] for a,b in zip(pts,pts[1:])]
    intervals=[b[0]-a[0] for a,b in zip(pts,pts[1:])]
    moving=[p for p in pts if motion_end is None or p[0]<=motion_end]
    active_gaps=[b[0]-a[0] for a,b in zip(moving,moving[1:])]
    return dict(count=len(pts),animated=sorted(set(r[4] for r in pts)),leading=sorted(set(r[3] for r in pts)),
        first_ms=ms(pts[0][0]-down),last_ms=ms(pts[-1][0]-down),
        start=pts[0][2]/1e6,end=pts[-1][2]/1e6,lowest=min(r[2] for r in pts)/1e6,
        highest=max(r[2] for r in pts)/1e6,negative_steps=sum(x<0 for x in steps),
        positive_steps=sum(x>0 for x in steps),max_step=max(map(abs,steps),default=0)/1e6,
        max_update_gap_ms=ms(max(intervals,default=0)),moving_gap_ms=ms(max(active_gaps,default=0)),max_call_ms=ms(max(b-a for a,b,p,l,m in pts)))
def numbers(pat,t):
    return [tuple(map(int,row)) for row in pat.findall(t)]
def state(row):
    at,lock,cover,opened,moving,edit,page,last,first,ready,today,showing,leading,hidden,progress,selected=row
    if ready!=1 or moving or edit or not 0<=first<=page<=last:return 0
    if lock==1:return 1
    if lock!=0:return 0
    if today==1 and leading==1 and opened==0 and hidden==0 and progress==1000000 and selected==1:return 5
    if progress>=0:
        if opened==1:return 4 if leading==0 and not hidden and progress==1000000 else 0
        if progress!=0 or hidden!=1:return 0
    if opened==1:return 4
    if opened!=0 or cover:return 0
    return 3 if page==last else 2
def ms(us):
    return round(us/1000,3)
def report(t):
    finishes=numbers(DONE,t)
    check(len(finishes)==1,'require a single desktop sequence')
    ok,count,finished=finishes[0]
    starts=BEGIN.findall(t);ends=numbers(END,t)
    check(count==len(starts)==len(ends),'incomplete motion markers')
    states=[tuple(int(x) if x else -1 for x in row) for row in STATE.findall(t)]
    installs=re.findall(r'p1ui: installed=(\d+) requested=(\d+)',t)
    check(len(installs)<=1 and 'p1ui: trace_dropped=' not in t and
          all(a==b and int(a)>0 for a,b in installs),'invalid timing hook coverage')
    swaps=numbers(SWAP,t)
    touches=numbers(TOUCH,t)
    commits=numbers(COMMIT,t)
    inputs=numbers(INPUT,t)
    positions=numbers(PATH,t)
    traces=[(key,int(a),int(b)) for key,a,b in TRACE.findall(t)]
    rows=[];prior=0;errors=[]
    for i,(begin,end) in enumerate(zip(starts,ends),1):
        n,kind,before,when,duration,hold=begin
        n,before,when,duration,hold=map(int,(n,before,when,duration,hold))
        q,after,up,settled=end
        check(n==i==q and prior<when<up<settled<=finished and kind in GEOMETRY,'gesture ordering')
        x0,y0,x1,y1,ms_req,hold_req=GEOMETRY[kind]
        check((duration,hold)==(ms_req,hold_req),'unexpected motion timing')
        previous=[row for row in states if row[0]<=when][-2:]
        result=[row for row in states if up<=row[0]<=settled][-2:]
        gated=(len(previous)==len(result)==2 and before>0 and after>0 and
            all(state(row)==before for row in previous) and all(state(row)==after for row in result))
        if not gated:errors.append('state:'+str(i))
        events=[r for r in touches if when<=r[-1]<=up]
        valid=([r[:4] for r in events]==contacts(kind)
            and all(a[-1]<=b[-1] for a,b in zip(events,events[1:])))
        row=dict(n=n,kind=kind,before=before,after=after,gated=gated,contacts_valid=valid)
        rows.append(row);prior=settled
        if not valid:
            errors.append('touch:'+str(n));continue
        down=events[0][-1];stop=down+(duration+250)*1000
        first=[r for r in swaps if down<=r[1]<=r[2]<=r[3]<stop]
        # A slow first layout can run beyond the nominal gesture window.
        # Attribute by entry time, then require completion before the next
        # stable state. Never discard a stall solely because it ran late.
        phases=[r for r in commits if down<=r[0]<stop and r[0]<=r[1]<=r[2]<settled]
        posted=[s for p,r,s in inputs if p==down and p<=r<=s<stop]
        row.update(held_ms=ms(events[-1][-1]-down),samples=len(events),swaps=len(first))
        if len(posted)==1:row['dispatch_ms']=ms(posted[0]-down)
        if len(first)>1 and all(a[-1]<b[-1] for a,b in zip(first,first[1:])):
            gaps=sorted(b[-1]-a[-1] for a,b in zip(first,first[1:]))
            row.update(ready_ms=ms(first[0][1]-down),present_ms=ms(first[0][-1]-down),
                median_ms=ms(statistics.median(gaps)),p95_ms=ms(gaps[math.ceil(.95*len(gaps))-1]),
                max_ms=ms(gaps[-1]),over_34_5_ms=sum(g>34500 for g in gaps),
                skipped_ids=sum(((a[0]+1)&0xffffffff)!=b[0] for a,b in zip(first,first[1:])))
        else:errors.append('swaps:'+str(i))
        if phases:
            a,b,c=max(phases,key=lambda v:v[1]-v[0])
            row.update(longest_precommit_ms=ms(b-a),precommit_start_ms=ms(a-down),longest_commit_ms=ms(max(s-r for p,r,s in phases)))
        else:errors.append('main:'+str(n))
        path=trajectory(positions,down,events[-1][-1],down+duration*1000)
        if path:row['trajectory']=path
        if installs:
            row['methods']=[dict(name=key,start_ms=ms(at-down),elapsed_ms=ms(dt))
                for key,at,dt in sorted(traces,key=lambda v:v[1]) if down<=at<stop and dt>=400]
    prep=re.findall(r'p1prepare: linked=(\d+) still=(\d+) us=(\d+) elapsed=(\d+) from=(\d+) to=(\d+)',t)
    skipped=re.findall(r'p1prepare: skipped overlay=(\d+) loaded=(\d+) container=(\d+) trailing=(\d+) existing=(\d+) leading=(-?\d+) hidden=(-?\d+) still=(\d+)',t)
    check(len(prep)+len(skipped)<=1,'multiple preparation attempts')
    setup=None
    if prep:
        linked,still,start,elapsed,src,dst=map(int,prep[0])
        setup=dict(linked=bool(linked),hidden_still=bool(still),direction=[src,dst],elapsed_ms=ms(elapsed),
                   before_motion=bool(starts and start+elapsed<int(starts[0][3])))
        if not (linked==still==1 and dst==0 and setup['before_motion']):errors.append('sidebar')
    if skipped:setup=dict(skipped=True,leading=int(skipped[0][5]),existing=int(skipped[0][4]),still=int(skipped[0][7]))
    checks=re.findall(r'p1prepare: home=([01]) recheck=(-?[01])',t)
    if checks:
        check(checks in ([('0','-1')],[('1','0')],[('1','1')]),'unexpected home gate')
        passed=checks==[('1','1')]
        check(bool(prep or skipped)==passed,'unexpected sidebar work after gate')
        if setup is None:setup=dict(skipped=True)
        setup['home_checks']=list(map(int,checks[0]))
    today=re.findall(r'p1today: loaded=(\d+) detached=(\d+) still=(\d+) us=(\d+) load=(\d+) layout=(\d+)',t)
    untouched=re.findall(r'p1today: skipped found=(\d+) loaded=(-?\d+) still=(\d+)',t)
    check(len(today)+len(untouched)<=1,'multiple preparation passes for Today')
    other_setup=None
    if today:
        loaded,off,still,start,load,layout=map(int,today[0])
        other_setup=dict(loaded=bool(loaded),detached=bool(off),still=bool(still),load_ms=ms(load),layout_ms=ms(layout),
                         before_motion=bool(starts and start+load+layout<int(starts[0][3])))
        if not (loaded==off==still==1 and other_setup['before_motion']):errors.append('today')
    elif untouched:other_setup=dict(skipped=True,found=int(untouched[0][0]),loaded=int(untouched[0][1]))
    drags=[r for r in rows if r['kind']=='drag']
    extended=any(r['kind'] in ('previous','today','close','reopen') for r in rows)
    other=[(r['kind'],r['before'],r['after']) for r in rows[-6:]]
    both=extended and other==[('previous',3,2),('today',2,5),('close',5,2),('next',2,3),('reopen',3,4),('back',4,3)]
    path=(len(drags)==3 and all(r['before']==3 and r['after'] in (3,4) for r in drags)
          and len([r for r in rows if r['kind']=='back' and r['before']==4 and r['after']==3])==3+int(extended)
          and (not extended or both))
    return dict(verified=bool(ok and path and not errors),completed=bool(ok),motion=rows,errors=errors,both_edges=both,
        trace=list(map(int,installs[0])) if installs else None,samples=len(states),preparation=setup,today_preparation=other_setup,
        page_range=sorted(set((r[6],r[7]) for r in states)),scene_images=False)
def evidence(d):
    files=sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:]))
    candidates=[b.decode('utf-8','replace').replace('\r','') for b in sequences(files) if b'p1ui: done ' in b]
    check(candidates,'no complete live desktop record')
    text=max(candidates,key=len)
    check('panic(cpu' not in text and not list(d.glob('*.rwrec')) and not list(d.glob('*.png')) and not list(d.glob('*.bgra')) and not list(d.glob('screen-*')),'unexpected run contents')
    return report(text)
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('number',type=int)
    a=ap.parse_args()
    check(1<=a.number<=999,'invalid trial')
    doc=json.loads((ROOT/f'evidence/p1/ios-{a.number}.json').read_bytes())
    check(doc['manual_return_verified'] and doc['returned_store']['installed_slot_verified'] and not doc['timer_configured'],'unverified diagnostic')
    data=evidence(PRIVATE/'runs'/doc['run']);data.update(run=doc['run'],root_sha256=doc['root_sha256'])
    write_json(ROOT/f'evidence/p1/ui-{a.number}.json',data)
    print('desktop',a.number,data['verified'],data['errors'],data['trace'],len(data['motion']))
