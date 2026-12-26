"""Check 1080p scratch renders, separately from user actions or release gates."""
import argparse,json,math,re,statistics
import camera_cycles as cam
import camera_lifetime as life
from camera_liveness import BEGIN,END,FIRST
from pack_ram import P,unpack_xnup
from store_camera import archive_preview,MEDIA
from ios_images import digest
from snapshot import ROOT,PRIVATE,check
from store_recovery import write_json

# A different process can leave a partial line before this entire write.
# Require the full camera prefix through newline and count prefixed rows.
ROW=re.compile(r'hakios: camera: P1video: n=(\d+) seq=(\d+) first=([01]) size=1920x1080 pf=420v vector=1 bytes=3110400 bad_rows=0 scalar=(\d+\.\d{3}) neon=(\d+\.\d{3})$',re.M)
def paired(t,row):
    marker=BEGIN+str(row['cycle'])
    check(t.count(marker)==1,'missing or repeated preview')
    part=t.split(marker,1)[1].split('argv[1] = K20-P1-camera-',1)[0]
    start,prior=cam.foreground_start(part)
    check(start and int(start[1])==row['session'] and prior==row.get('cancelled_reservations',[]),
          'inconsistent sensor session')
    finish='raphael-camera: session=%d end ok=1 stopped=1 cleanup=1 '%row['session']
    check(part.count(finish)==1 and FIRST in part and part.index(finish)>part.index(FIRST)>start.end(),
          'missing active preview interval')
    main=part[part.index(FIRST):part.index(finish)]
    pairs=ROW.findall(main)
    want=list(range(30,min(row['callbacks'],360),60))
    check(len(pairs)==part.count('P1video:')==len(want) and len(want)>=2,'missing or failed compare')
    out=[]
    for (n,seq,first,a,b),expected in zip(pairs,want):
        a,b=float(a),float(b)
        check(int(n)==expected and int(first)==(expected//60)%2 and
            int(seq)>(out[-1]['sequence'] if out else 0) and
            all(math.isfinite(x) and x>0 for x in (a,b)),'inconsistent comparison')
        out.append(dict(callbacks_before_pair=expected,sequence=int(seq),neon_first=bool(int(first)),
                        scalar_ms=a,neon_ms=b))
    return out

TAKEN='p1ui-owner: physical input, script disabled'
SKIP='p1ui-owner: skipped request, ownership=1'
STILL='output=StillImage graph=1 pool='
RECORD=r'VideoRecordingInProgress = [^\n]{1,128}value = true'
def before_takeover(t,cycles):
    """Limit a measurement to fully logged work before physical takeover.

    This has a distinct report and never satisfies the preview release gate.
    Validate the scope using real close/drain events; the timing comparison
    itself ends *before* the first touch. Keep subsequent faults explicit.
    """
    check(t.count(TAKEN)==t.count(SKIP)==t.count(END)==1 and
          t.count('p1ui-owner: guarded RAM input ready')==1 and
          t.count('p1ui-owner: allowed request camera=1')==3 and
          t.count('p1ui-owner: allowed request camera=0')==2 and
          t.index(BEGIN+'3')<t.index(TAKEN)<t.index(SKIP)<t.index(END),
          'not a third-preview handoff')
    prefix=t[:t.index(TAKEN)]
    check(not any(x in prefix for x in (STILL,'p1ui-owner: skipped','panic(cpu','THE KERNEL HUNG')) and
          not any(re.search(rx,prefix) for rx in (RECORD,cam.MEDIA_CRASH,cam.CAMERA_CRASH,cam.WORKER_FAULT)) and
          prefix.count('P1video:')==t.count('P1video:')==18 and
          len(ROW.findall(prefix))==18 and prefix.endswith('\n') and
          re.findall(r'p1ui-owner: allowed request camera=(\d+)',prefix)==list('10101'),
          'compares incomplete or interleaved with capture, input or fault')
    check(cycles['done'] and not cycles['all_cycles_verified'] and
          [r['cycle'] for r in cycles['cycles']]==[1,2,3] and
          [r['settings_opened'] for r in cycles['cycles']]==[True,True,False],
          'different preview history')
    rows=cycles['cycles']
    check(all(r['callbacks']>=331 and r['stream_closed'] and r['advancing'] and r['camera_opened']
          and r['preview_started'] and r['callback_count_verified'] and r['gap_statistics_verified']
          and r['tuning_loaded'] and r['lsc_cached'] and
          0<r['preview_at_stop']<=r['callbacks']<=r['kernel_delivered']<=r['dma_completed']
          for r in rows),'incomplete preview data')
    joins=list(life.DONE.finditer(t))
    check(len(joins)>=4 and joins[2].end()<t.index(TAKEN)<joins[3].start()<t.index(SKIP),
          'unconfirmed preview worker return')
    measured=t[:joins[3].end()]
    workers=life.events(measured)
    check([w['session'] for w in workers['workers'][1:]]==[r['session'] for r in rows]
          and len(workers['prefetch'])==4,'inconsistent physical sessions')
    stats=metrics(measured,rows)
    stats.update(scope='pre_touch_render_only',hands_off_release_accepted=False,
        automated_settings_returns=2,physical_takeover_during_cycle=3,
        still_delivery_after_touch=t[t.index(TAKEN):].count(STILL),
        media_abnormal_exits_after_touch=len(re.findall(cam.MEDIA_CRASH,t[t.index(TAKEN):])),
        errors_in_run=cycles['errors'],work_before_and_including_third_join=workers)
    return stats

def handoff(d,cycles):
    files=sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:]))
    parts=list(cam.sequences(files))
    # Count no repeated ring bytes. The same continuous interval must contain
    # initialization, the script end, and all of the measured samples.
    possible=[v for v in parts if b'p1ui-owner: guarded RAM input ready' in v and END.encode() in v]
    check(len(possible)==1 and all(b'P1video:' not in v for v in parts if v is not possible[0]),
          'ambiguous or interrupted handoff interval')
    return before_takeover(possible[0].decode('utf8','replace').replace('\r',''),cycles)

def replay(d,cycles):
    check(cycles['all_cycles_verified'] and cycles['tuned_each_cycle'] and cycles['auxiliary_sessions_closed']
        and not cycles['saved_framebuffers'] and not cycles['errors'] and len(cycles['cycles'])==3,
        'need three clean physical camera cycles')
    files=sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:]))
    parts=list(cam.sequences(files))
    check(len(parts)==1,'requires an unbroken, non-duplicated live record')
    t=parts[0].decode('utf8','replace').replace('\r','')
    check(t.count(END)==1 and t.count('p1ui-owner: allowed request camera=1')==3 and
          t.count('p1ui-owner: allowed request camera=0')==3 and
          'p1ui-owner: physical input' not in t and 'p1ui-owner: skipped' not in t,
          'unexpected input or launch')
    check(not re.search(RECORD,t) and STILL not in t,'unexpected capture')
    result=metrics(t,cycles['cycles'])
    result['live_bytes']=len(parts[0])
    return result

def metrics(t,cycles):
    rows=[]
    for row in cycles:
        pairs=paired(t,row)
        for item in pairs:item.update(cycle=row['cycle'],session=row['session'])
        rows.extend(pairs)
    check(len(rows)==t.count('P1video:') and all(a['sequence']<b['sequence'] for a,b in zip(rows,rows[1:])),
          'unassigned or out-of-order comparisons')
    def med(name,part):
        return round(statistics.median(x[name] for x in part),4)
    def timing(part):
        a=med('scalar_ms',part);b=med('neon_ms',part)
        return dict(n=len(part),scalar_median_ms=a,neon_median_ms=b,
              median_pair_ratio=round(statistics.median(x['scalar_ms']/x['neon_ms'] for x in part),4),
              faster_pairs=sum(x['neon_ms']<x['scalar_ms'] for x in part))
    return dict(size=[1920,1080],pixel_format='420v',planes=2,
        markers_after_partial_lines=sum(m.start()>0 and t[m.start()-1]!='\n' for m in ROW.finditer(t)),
        actual_input=True,private_scratch_buffers=True,compared_active_bytes=3110400*len(rows),
        differing_rows=0,encoding_tested=False,paired_render_only=True,rows=rows,
        statistics=timing(rows),by_order={key:timing([x for x in rows if x['neon_first']==value])
                for key,value in [('scalar_first',False),('neon_first',True)]})

def report(n,partial=False):
    doc=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    check(doc['manual_return_verified'] and doc['returned_store']['installed_slot_verified'] and
          doc['installed_source']['data']=='ram' and not doc['kernel_panic_in_received_log'] and
          not doc['timer_configured'],'requires clean temporary return')
    d=PRIVATE/'runs'/doc['run'];trial=P/f'out/validated/ios-{n}'
    image=trial/'root-camcycle.apfs'
    payload=unpack_xnup((d/'ios.xnup').read_bytes())
    check(digest(image)==doc['root_sha256'] and payload['ramdisk']==image.read_bytes() and
          payload['kernel']==(trial/'kernel.macho').read_bytes() and digest(trial/'kernel.macho')==doc['kernel_sha256'] and
          payload['cmdline'].rstrip(b'\0').split().count(b'p1_ui_guard=1')==1,'different trial inputs')
    tree=archive_preview(image,cam.guarded_jobs())
    check(b'P1video: n=' in (tree/MEDIA).read_bytes() and b'Raphael 1080p preview:' in (tree/MEDIA).read_bytes(),
          'missing paired renderer')
    cycles=cam.evidence(d)
    check(cycles==doc['camera_cycles'],'different preview evidence')
    result=handoff(d,cycles) if partial else replay(d,cycles)
    result.update(trial=n,run=d.name,kernel_sha256=doc['kernel_sha256'],image_sha256=digest(image),
                  media_sha256=digest(tree/MEDIA))
    kind='camera-video-handoff' if partial else 'camera-video'
    write_json(ROOT/f'evidence/p1/{kind}-{n}.json',result)
    print(result['statistics'],result['by_order'])
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('trial',type=int)
    p.add_argument('--pre-touch',action='store_true',help='separate partial report, never release evidence')
    a=p.parse_args()
    report(a.trial,a.pre_touch)
