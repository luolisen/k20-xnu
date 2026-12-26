"""Cross-check Camera.app callback gaps and whole-screen swaps in one log.

No scene, buffer or image is read. A swap is a display-driver observation,
not a claim that Camera.app drew a different pixel on that swap.
"""
import argparse,json,re
from camera_cycles import sequences,evidence,foreground_start
from camera_scanout import scanout,SWAP,TOUCH
from snapshot import PRIVATE,ROOT,check
from ios_images import digest
from pack_ram import P
from store_recovery import write_json

BEGIN='argv[1] = K20-P1-camera-open-'
END='argv[1] = K20-P1-camera-cycles-done'
FIRST='PrimaryScaler: the first picture given'
LAUNCH='asked to open camera://: it does'
CLOSE='asked to open prefs:root=DISPLAY: it does'

def single(text,row):
    n,s=row['cycle'],row['session']
    marker=BEGIN+str(n)
    if marker not in text:return None
    text=text.split(marker,1)[1].split('argv[1] = K20-P1-camera-',1)[0]
    start=f'raphael-camera: session={s} start=1,'
    finish=f'raphael-camera: session={s} end ok=1 stopped=1 cleanup=1 '
    if not all(x in text for x in (LAUNCH,start,FIRST,CLOSE,finish)):return None
    selected,cancelled=foreground_start(text)
    if not selected or int(selected[1])!=s or cancelled!=row.get('cancelled_reservations',[]):return None
    joined=re.compile(r'Raphael stream stop complete: ([0-9.]+) ms, worker-joined=1').search(text,selected.end())
    if not joined or not text.index(LAUNCH)<text.index(start)<text.index(FIRST)<text.index(finish)<joined.start():return None
    segment=text[:joined.end()]
    if segment.count(FIRST)!=1 or len(re.findall(r'raphael-camera: session=\d+ start=1,',segment))!=1+len(cancelled):return None
    if TOUCH.search(segment):return None
    stop=re.compile(r'stream: stop \((\d+) frames, (\d+) pictures given\)').search(segment,selected.end())
    if not stop or not text.index(FIRST)<stop.start()<text.index(finish):return None
    if int(stop[2])!=row['preview_at_stop'] or float(joined[1])!=row['worker_join_ms']:return None
    stats=scanout(segment)
    if not stats or not stats['ordered'] or stats['gestures']:return None
    stats.pop('gestures')
    # Include the display during launch separately from the active preview.
    # Use only swaps stamped within the two log markers. These intervals
    # do not specify the time that the Camera layer became visible.
    opening=text.split(LAUNCH,1)[1].split(FIRST,1)[0]
    ds=[int(done) for i,a,b,done in SWAP.findall(opening)]
    if any(a>=b for a,b in zip(ds,ds[1:])):return None
    return dict(cycle=n,session=s,callbacks=row['callbacks'],callback_fps=row['callback_fps'],
                callback_elapsed_ms=row['callback_elapsed_ms'],max_callback_gap_ms=row['max_gap_ms'],
                callbacks_ge250_ms=row['gaps_ge250_ms'],joined_ms=row['worker_join_ms'],
                launch_swaps=len(ds),launch_max_between_swaps_ms=max(((b-a)/1000 for a,b in zip(ds,ds[1:])),default=None),
                preview_display=stats,delta_span_ms=round(stats['span_ms']-row['callback_elapsed_ms'],3))

def replay(d,cam):
    check(cam['done'] and cam['all_cycles_verified'] and cam['auxiliary_sessions_closed'] and
          cam['tuned_each_cycle'] and cam['gap_statistics_complete'] and not cam['errors'] and
          not cam['saved_framebuffers'] and not any(f.suffix in ('.png','.rwrec','.bgra') for f in d.iterdir()),
          'incomplete or unexpected camera session')
    chunks=[b.decode('utf-8','replace').replace('\r','') for b in
            sequences(sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:])))]
    check(any(END in t for t in chunks),'missing live completion')
    rows=[]
    for r in cam['cycles']:
        records=[v for t in chunks if (v:=single(t,r))]
        check(records and all(v==records[0] for v in records),'unverified contiguous display cycle '+str(r['cycle']))
        rows.append(records[0])
    check([v['cycle'] for v in rows]==[1,2,3] and all(a['session']<b['session'] for a,b in zip(rows,rows[1:])),
          'wrong preview order')
    return dict(run=d.name,cycles=rows,callbacks=sum(v['callbacks'] for v in rows),
            whole_screen_swaps=sum(v['preview_display']['swaps'] for v in rows),
            callback_gaps_ge250_ms=sum(v['callbacks_ge250_ms'] for v in rows),
            swap_gaps_ge250_ms=sum(v['preview_display']['ge250_ms'] for v in rows),
            swap_gaps_ge1000_ms=sum(v['preview_display']['ge1000_ms'] for v in rows),
            camera_layer_pixels_measured=False,physical_taps_tested=False,scene_images=False)

def collect(n):
    check(1<=n<=999,'invalid cycle number')
    doc=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    trial=P/f'out/validated/ios-{n}';d=PRIVATE/'runs'/doc['run']
    args=(trial/'trial-args').read_text().splitlines()
    check(args[:5]==['camcycle','--installed',doc['installed_source']['package'],'--profile','perf']
          and args[-2:]==['--rear-warmup','4'] and doc['installed_source']['data']=='ram' and
          digest(trial/'kernel.macho')==doc['kernel_sha256'] and digest(trial/'root-camcycle.apfs')==doc['root_sha256']
          and doc['manual_return_verified'] and doc['returned_store']['installed_slot_verified']
          and not any(doc[k] for k in ('kernel_panic_in_received_log','screens_received','timer_configured','heartbeat_lost'))
          and doc['springboard_finished'] and not doc['gl']['errors'],'wrong preview experiment')
    cam=evidence(d)
    check(cam==doc['camera_cycles'],'preview evidence differs')
    result=replay(d,cam)
    result.update(kernel_sha256=doc['kernel_sha256'],root_sha256=doc['root_sha256'])
    write_json(ROOT/f'evidence/p1/camera-display-{n}.json',result)
    print(n,[(v['callbacks'],v['max_callback_gap_ms'],v['preview_display']['swaps'],
               v['preview_display']['max_ms'],v['delta_span_ms']) for v in result['cycles']])
    return result
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('cycle',type=int)
    collect(ap.parse_args().cycle)
