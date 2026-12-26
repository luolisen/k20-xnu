"""Inspect the dedicated Objective-C Metal client's IOSurface readbacks.
Check each active byte's digest independently, and reject stale/missing frames.
"""
from functools import lru_cache
from snapshot import check

@lru_cache
def expected(planar,frame):
    width=126 if planar else 73*4
    value=2166136261
    for i,height in enumerate((62,31) if planar else (37,)):
        for y in range(height):
            seed=19+71*i+7*y+frame*37
            for x in range(width):
                value=((value^((seed+5*x+frame*x%31)&255))*16777619)&0xffffffff
    return value

def parse(t):
    if 'P1surf:' not in t:return {}
    from gnss_device import records
    rows=records(t,'P1surf')
    def take(names):
        check(rows and list(rows[0])==names.split(),'missing or malformed Metal surface report')
        return rows.pop(0)
    start=take('begin published');dev=take('device identity')
    check(start['begin']==1 and 0<=dev['identity']<=dev['device']<=start['published']<=1,'invalid Metal provider')
    cases=[];submitted=0
    bidirectional=bool(rows and 'directions' in rows[0])
    if bidirectional:check(take('directions')['directions']==2,'missing reverse IOSurface tests')
    count=8 if bidirectional else 4
    if dev['identity']:
        for transfer in range(count):
            reverse=int(transfer>=4);flush=int(not (transfer&2));planar=transfer&1
            if bidirectional:check(take('reverse')['reverse']==reverse,'wrong transfer direction')
            def case(names):
                item=take('layout flush '+names)
                check(item.pop('layout')==planar and item.pop('flush')==flush,'out-of-order surface case')
                return item
            layout=None;frames=[]
            if rows and 'planes' in rows[0]:
                layout=case('planes pitch allocation')
                check(layout['planes']==1+planar and layout['pitch']==(192 if planar else 320) and
                      (24576 if planar else 12288)<=layout['allocation']<=65536,'invalid surface layout')
                while rows and 'frame' in rows[0]:
                    frame=case('frame checked bad0 bad1 stale guard hash wait_us'+(' advanced' if bidirectional else ''))
                    if bidirectional:check(frame['advanced'] in (0,1),'invalid surface seed state')
                    padding=((192-126)*93 if planar else (320-292)*37) if reverse else ((256-126)*93 if planar else (512-292)*37)
                    cnt=frame['frame'];bad=frame['bad0']+frame['bad1']
                    check(cnt==len(frames)+1<=16 and frame['checked']==(126*93 if planar else 292*37)
                          and 0<=frame['bad0']<=(126*62 if planar else 292*37) and
                          0<=frame['bad1']<=(126*31 if planar else 0) and 0<=frame['stale']<=(bad if cnt>1 else 0)
                          and 0<=frame['guard']<=padding
                          and frame['wait_us']>0 and 0<=frame['hash']<=0xffffffff and
                          (bad or frame['hash']==expected(planar,cnt)),'inconsistent surface readback')
                    check(not frames or not any(frames[-1][k] for k in ('bad0','bad1','guard')),
                          'continued after a bad frame')
                    frames.append(frame)
            result=case('result')['result']
            mismatch=bool(frames and any(frames[-1][k] for k in ('bad0','bad1','guard')))
            check((result==0 or 10<=result<=(24 if reverse else 22)) and (result==21)==mismatch and
                  (result==0)==(len(frames)==16 and not mismatch) and
                  (result==22 or (layout is None)==(10<=result<=16)),'inconsistent surface result')
            submitted+=len(frames)
            cases.append(dict(format='NV12' if planar else 'BGRA8',explicit_cpu_flush=bool(flush),
                layout=layout,frames=frames,result=result,passed=result==0,
                **(dict(direction='gpu_to_cpu' if reverse else 'cpu_to_gpu',seed_changes=sum(f['advanced'] for f in frames))
                if bidirectional else {})))
    extra={}
    if bidirectional:
        reasons=take('unanswered priority background binary layouts other detail')
        check(min(reasons.values())>=0 and reasons['detail'] in (0,1),'invalid frontend note counts')
        extra['classifications']=reasons
        if rows and 'device_layout' in rows[0]:
            labels=take('device_layout texture_adopted texture_missing')
            check(min(labels.values())>=0 and sum(labels.values())<=reasons['other'],
                  'inconsistent device configuration notices')
            extra['device_notes']=dict(**labels,unclassified=reasons['other']-sum(labels.values()))
    events=take('commits completed errors setup_notes runtime_notes')
    end=take('passed missing problems code')
    if bidirectional:
        check(sum(reasons.values())-reasons['detail']==events['setup_notes']+events['runtime_notes']
              and (not reasons['detail'] or end['problems']),'unmatched frontend note counts')
    check(not rows and end['passed']==sum(c['passed'] for c in cases) and
          0<=events['completed']<=events['commits']<=16*count and submitted<=events['commits'] and
          min(*events.values(),*end.values())>=0,'unmatched Metal events')
    ok=end['passed']==count and not end['missing'] and not events['errors'] and events['commits']==events['completed']==16*count
    check(end['code']==(0 if ok else 5),'inconsistent Metal completion')
    frames=[r for case in cases for r in case['frames']]
    return dict(surfaces=dict(dedicated_service=bool(start['published']),identity_matches=bool(dev['identity']),
        cases=cases,events=events,terminal=end,**extra,all_passed=ok,readbacks=len(frames),
        checked_bytes=sum(f['checked'] for f in frames),incorrect=sum(f['bad0']+f['bad1'] for f in frames),
        damaged_padding=sum(f['guard'] for f in frames),stale=sum(f['stale'] for f in frames),
        scope='Per-process MTLDevice using the Raphael service. Real IOSurface allocations filled with test patterns. No camera, UI capture or global Metal replacement.'))
