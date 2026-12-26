"""Locate five service launch notices in verified Camera.app foreground runs.

The launchd records and screen swaps have different clocks. Brackets refer to
log insertion order only. A shared interval does not establish causality.
"""
import argparse,bisect,json,re
import camera_cycles as cycles,camera_health as health,camera_latency as latency
from camera_liveness import BEGIN,SWAP
from snapshot import ROOT,PRIVATE,check
from store_recovery import write_json

SERVICES={'maps.destinationd':'destinationd','FileCoordination':'filecoordinationd',
          'navd':'navd','Maps.mapspushd':'mapspushd','pasteboard.pasted':'pasted'}
SPAWN=re.compile(r'^com\.apple\.xpc\.launchd\|[^\n]*?\(user/501/com\.apple\.('+
                 '|'.join(map(re.escape,SERVICES))+r') \[(\d+)\]\) <Notice>: Successfully spawned '
                 r'(\w+)\[(\d+)\] because ipc \(mach\)\s*$',re.M)

def bracket(segment,intervals,before='',after=''):
    stamps=[(m.start(),int(m[4])) for m in SWAP.finditer(segment)]
    check(len(stamps)>1 and all(a[1]<b[1] for a,b in zip(stamps,stamps[1:])),'unordered display clock')
    # A service can start between the activation marker and the first
    # in-app swap. Keep the event in its true phase and use only the adjacent
    # observed swap from the very same, contiguous URL request.
    prev=list(SWAP.finditer(before));nxt=SWAP.search(after)
    rows=[]
    for m in SPAWN.finditer(segment):
        label,pid,executable,child=m.groups()
        check(pid==child and executable==SERVICES[label],'inconsistent service notice')
        i=bisect.bisect_left(stamps,(m.start(),))
        check((i or prev) and (i<len(stamps) or nxt),'launch notice without adjacent screen swaps')
        a=stamps[i-1][1] if i else int(prev[-1][4])
        b=stamps[i][1] if i<len(stamps) else int(nxt[4])
        check(a<b,'unordered bounding swaps')
        row=dict(service=label,preceding_swap_us=a,following_swap_us=b,
            overlapping_long_callbacks=[v['n'] for v in intervals if a<v['us'] and b>v['us']-v['span']])
        if i==0 or i==len(stamps):row['crosses_marker']='begin' if not i else 'end'
        rows.append(row)
    # Never turn a truncated, malformed or interleaved notice into a negative.
    possible=[s for s in segment.splitlines() if 'Successfully spawned ' in s and
              any(('(user/501/com.apple.'+k+' [') in s for k in SERVICES)]
    check(len(rows)==len(possible),'unparsed service notice')
    return rows

def one(t,row):
    if not health.cycle(t,row):return None
    section=t.split(BEGIN+str(row['cycle']),1)[1].split('argv[1] = K20-P1-camera-',1)[0]
    frames=latency.one(t,row) if 'P1cb:' in section else None
    if frames:check(frames['session']==row['session'],'unknown callback session')
    before,rest=section.split('p1camui: begin',1)
    active,after=rest.split('p1camui: end',1)
    intervals=frames['intervals'] if frames else []
    rows=bracket(active,intervals,before,after)
    nearby={n for r in rows for n in r['overlapping_long_callbacks']}
    notes=[]
    for v in intervals:
        if v['n'] not in nearby:continue
        info=dict(callback=v['n'],span_us=v['span'],dominant=v['dominant'],
                  serial_wall_us=v['parts']['stats']+v['parts']['controls'])
        if v.get('worker_cpu_valid'):
            info.update(serial_cpu_ns=v['stats_cpu_ns']+v['controls_cpu_ns'],
                        serial_wall_minus_cpu_us=v['serial_wall_minus_cpu_us'])
        notes.append(info)
    return dict(cycle=row['cycle'],session=row['session'],callback_timing=bool(frames),
                max_gap_ms=row['max_gap_ms'],notices=rows,overlaps=notes,
                observed_before_active=[m[1] for m in SPAWN.finditer(before)],
                observed_after_active=[m[1] for m in SPAWN.finditer(after)])

def collect(n):
    doc=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    d=PRIVATE/'runs'/doc['run'];cam=doc['camera_cycles']
    check(doc['manual_return_verified'] and doc['returned_store']['installed_slot_verified'] and
          not doc['timer_configured'] and cam==cycles.evidence(d) and cam['all_cycles_verified'] and
          cam['gap_statistics_complete'] and not cam['errors'] and not cam['saved_framebuffers'],'unverified preview')
    chunks=[s.decode('utf8','replace').replace('\r','') for s in
            cycles.sequences(sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:])))]
    result=[]
    for row in cam['cycles']:
        matches=[v for t in chunks if (v:=one(t,row))]
        check(matches and all(v==matches[0] for v in matches),'missing or conflicting foreground markers')
        result.append(matches[0])
    check([v['cycle'] for v in result]==[1,2,3] and
          len(set(v['callback_timing'] for v in result))==1,'inconsistent timing coverage')
    data=dict(run=d.name,cycles=result,watched_services=sorted(SERVICES),log_order_only=True,
              causal_attribution=False,scene_images=False)
    write_json(ROOT/f'evidence/p1/camera-load-{n}.json',data)
    print(n,[(len(r['notices']),r['max_gap_ms'],[(x['callback'],x['span_us']) for x in r['overlaps']]) for r in result])
    return data

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('trial',type=int,nargs='+')
    for n in p.parse_args().trial:collect(n)
