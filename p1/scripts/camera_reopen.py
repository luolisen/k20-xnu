"""Measure actual Camera switch intervals and sensor teardown before re-entry."""
import argparse,json,re
from snapshot import ROOT,PRIVATE,check
from store_recovery import write_json
from store_root import POOL,matches_image
from pack_ram import P
from ios_images import digest
from camera_liveness import single,BEGIN,END
from camera_qos import manifest
import camera_cycles as cam,camera_queue,camera_vector

def switch_times(t,rows):
    markers=[BEGIN+str(i) for i in (1,2,3)]+[END]
    if not all(v in t for v in markers):return None
    check(all(t.count(v)==1 for v in markers) and
          [t.index(v) for v in markers]==sorted(t.index(v) for v in markers),'repeated or unordered reopen test')
    clocks=[];extra=[];cancelled=[];idle=[]
    for marker,nxt,row in zip(markers,markers[1:],rows):
        if not single(t,row):return None
        part=t.split(marker,1)[1].split(nxt,1)[0]
        match=re.findall(r'p1camclock: (open|close) us=(\d+)(?=\s|$)',part)
        check([m[0] for m in match]==['open','close'] and part.count('p1camclock:')==2,'unpaired switch markers')
        op,cl=(int(m[1]) for m in match)
        finish=f"raphael-camera: session={row['session']} end ok=1 stopped=1 cleanup=1 "
        # FigCaptureStream can call Stop again from invalidate/finalize.
        # A duplicate completion after the sensor closed is not another
        # worker. Require its paired Stop and no additional sensor start.
        start,prior=cam.foreground_start(part)
        check(start and int(start[1])==row['session'] and prior==row.get('cancelled_reservations',[]),
              'unverified earlier reservation')
        cancelled.append(prior)
        stops=list(re.compile(r'stream: stop \(\d+ frames, \d+ pictures given\)').finditer(part,start.end()))
        joins=list(re.compile(r'Raphael stream stop complete: [\d.]+ ms, worker-joined=1').finditer(part,start.end()))
        check(stops and len(stops)==len(joins)==part.count('Raphael stream stop complete:',start.end()) and
              op<cl and part.index('p1camclock: open')<part.index('p1camclock: close')<
              stops[0].start()<part.index(finish)<joins[0].start() and
              all(a.end()<=b.start() for a,b in zip(joins,stops[1:])) and
              all(a.end()<=b.start() for a,b in zip(stops,joins)) and
              len(re.findall(r'raphael-camera: session=\d+ start=1,',part))==1+len(prior),
              'unfinished stream before reopen')
        extra.append(len(joins)-1)
        idle.append(part.count('Raphael stream stop idle:',joins[0].end()))
        clocks.append((op,cl))
    check(len(clocks)==3 and all(a[1]<b[0] for a,b in zip(clocks,clocks[1:])),'overlapping requests')
    return dict(open_to_close_ms=[(cl-op)/1000 for op,cl in clocks],
                close_to_reopen_ms=[(b[0]-a[1])/1000 for a,b in zip(clocks,clocks[1:])],
                foreground_joined_before_next_marker=True,additional_stop_calls=extra,
                explicit_idle_stops=idle,cancelled_before_preview=cancelled)

def collect(slow,rapid):
    args=None;entries=None;results=[]
    for n,preset in ((slow,30),(rapid,'rapid')):
        get=lambda k:json.loads((ROOT/f'evidence/p1/{k}-{n}.json').read_bytes())
        doc=get('ios');d=PRIVATE/'runs'/doc['run'];trial=P/f'out/validated/ios-{n}'
        ref=trial/'root-camcycle.apfs';tree=POOL/digest(ref)
        p=(digest(trial/'kernel.macho'),digest(trial/'loader.efi'),(trial/'trial-args').read_bytes())
        check(doc['kernel_sha256']==p[0] and (args is None or p==args) and matches_image(tree,ref) and
              (tree/'etc/rc.jobs').read_bytes()==cam.timed_jobs(preset),'wrong boot inputs')
        args=p;items=manifest(tree)
        if entries is None:entries=items
        else:
            check(entries.keys()==items.keys() and {k for k in entries if entries[k]!=items[k]}=={'etc/rc.jobs'}
                  and items['etc/rc.jobs'][0]==entries['etc/rc.jobs'][0],'differences beyond the wait schedule')
        queue=camera_queue.collect(n);h=get('camera-health');lat=get('camera-latency')
        rows=doc['camera_cycles']['cycles']
        check(bool(h.get('rapid_reopen'))==(preset=='rapid') and doc['camera_cycles']['auxiliary_sessions_closed']
              and h['run']==queue['run']==lat['run']==d.name,'wrong timing or open session')
        camera_vector.prepared(d,rows,True)
        traces=[s for b in cam.sequences(sorted(d.glob('live-*.log')))
            if (s:=switch_times(b.decode(errors='replace').replace('\r',''),rows))]
        check(traces and all(v==traces[0] for v in traces),'no complete reopen trace')
        results.append(dict(trial=n,run=d.name,root=tree.name,**traces[0],main_ge250_ms=h['main_ge250_ms'],
            missing_after_first=h['missing_after_first'],callbacks=lat['callbacks'],max_callback_ms=lat['max_gap_ms'],
            worker_join_ms=[v['worker_join_ms'] for v in rows],
            camera_ready_ms=[v['request_to_preview_ms'] for v in h['cycles']],
            current_history_ms=[v['request_to_first_current_history_ms'] for v in queue['cycles']],
            advancing=[v['source_history']['current_advancing'] for v in queue['cycles']],
            current_max_ms=[v['source_history']['max_current_interval_ms'] for v in queue['cycles']],
            noncurrent=[v['source_history']['noncurrent'] for v in queue['cycles']]))
    result=dict(kernel=args[0],loader=args[1],entries=len(entries),changed='etc/rc.jobs',results=results,
                optical_output_measured=False,screen_capture=False)
    write_json(ROOT/f'evidence/p1/camera-reopen-{slow}-{rapid}.json',result)
    for v in results:print(v['trial'],v['close_to_reopen_ms'],v['current_history_ms'],v['advancing'],v['max_callback_ms'])
    return result
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('reference',type=int);ap.add_argument('rapid',type=int)
    a=ap.parse_args();collect(a.reference,a.rapid)
