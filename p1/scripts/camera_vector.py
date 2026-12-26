"""Matched ARM64 preview trials. The sink is sampled only when frames arrive."""
import argparse,json,re
from snapshot import ROOT,PRIVATE,check
from store_recovery import write_json
from store_root import POOL,matches_image
from store_camera import MEDIA
from pack_ram import P
from ios_images import digest
from camera_liveness import single,BEGIN,FIRST
import camera_cycles as cycles,camera_metrics,camera_load,camera_queue,camera_qos

MARK='Raphael preview SIMD:'
READY=MARK+' width=1504 height=1128 ready=1'

def verify_marker(section,session,enabled):
    start='raphael-camera: session='+str(session)+' start=1,'
    end='raphael-camera: session='+str(session)+' end ok=1 stopped=1 cleanup=1 '
    check(section.count(start)==section.count(end)==section.count(FIRST)==1 and
          section.index(start)<section.index(FIRST)<section.index(end),'preview session mismatch')
    check(section.count(MARK)==int(enabled),'unexpected SIMD record count')
    if enabled:
        m=re.search(re.escape(READY)+r'(?=\s|$)',section)
        check(m and section.index(start)<m.start()<section.index(FIRST),'unverified vector preparation')
    return enabled

def prepared(d,rows,enabled):
    files=sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:]))
    spans=[s.decode(errors='replace').replace('\r','') for s in cycles.sequences(files)]
    out=[]
    for row in rows:
        records=[]
        for t in spans:
            if not single(t,row):continue
            section=t.split(BEGIN+str(row['cycle']),1)[1].split('argv[1] = K20-P1-camera-',1)[0]
            records.append(verify_marker(section,row['session'],enabled))
        check(records and all(v==enabled for v in records),'missing vector record')
        out.append(records[0])
    check(len(out)==3,'missing preview cycle')
    return out

def compare(a,b):
    check(a!=b,'independent trials required')
    entries=params=None
    results=[]
    for n,enabled in ((a,False),(b,True)):
        read=lambda k:json.loads((ROOT/f'evidence/p1/{k}-{n}.json').read_bytes())
        doc=read('ios');trial=P/f'out/validated/ios-{n}'
        img=trial/'root-camcycle.apfs'
        p=(digest(trial/'kernel.macho'),(trial/'trial-args').read_bytes(),digest(trial/'loader.efi'))
        check(p[0]==doc['kernel_sha256'] and (params is None or params==p),'different kernel, loader or arguments')
        params=p
        root=POOL/digest(img)
        check(root.name==doc['root_sha256'] and matches_image(root,img) and
              (MARK.encode() in (root/MEDIA).read_bytes())==enabled,'wrong preview image')
        manifest=camera_qos.manifest(root)
        if entries is None:entries=manifest
        else:camera_qos.match(entries,manifest)
        q=camera_queue.collect(n);lat=read('camera-latency');svc=camera_load.collect(n)
        camera_metrics.collect(n);timing=read('camera-timings')
        summary=camera_qos.summarize(n,doc,lat,svc,read('camera-health'),read('camera-display'))
        check(summary['requested']==0 and summary['previous']==summary['current'] and
              q['run']==summary['run']==timing['run'] and q['media']==summary['media_sha256'] and
              summary['callbacks']==timing['primary_callbacks'] and timing['calibrated'],'unmatched timings')
        ready=prepared(PRIVATE/'runs'/doc['run'],doc['camera_cycles']['cycles'],enabled)
        for cycle,v in zip(summary['cycles'],q['cycles']):
            check(v['cycle']==cycle['cycle'] and cycle['callbacks']==v['source_frames'],'inconsistent counts')
            h=v['source_history']
            cycle.update(current_changes=h['current_changes'],current_advancing=h['current_advancing'],
                first_current_history_ms=v['request_to_first_current_history_ms'],
                first_queue_input_ms=v['request_to_first_queue_input_ms'],
                max_current_interval_ms=h['max_current_interval_ms'],current_ge250_ms=h['current_ge250_ms'],
                invalid_after_start=v['history_invalid_after_start'],render_inputs=v['render_inputs'],
                reported_drops=v['reported_drops'],other_pts=h['noncurrent'])
        summary.update(simd_compiled=enabled,simd_ready_first_output=ready,render=timing['render'],
            sampled_exposures=timing['sampled_exposures'],dominant_counts=lat['dominant_counts'],
            input_clock='sampled at render before submission',layer_pixels_verified=False)
        results.append(summary)
    check(results[0]['current']==results[1]['current'] and results[0]['run']!=results[1]['run'],
          'different QoS or reused session')
    result=dict(kernel_sha256=params[0],loader_sha256=params[2],entries=len(entries),
        changed_path=MEDIA,results=results,independent_boots=True,causal_attribution=False,
        render_sample_median_ratio=round(results[0]['render']['median_ms']/results[1]['render']['median_ms'],4))
    write_json(ROOT/f'evidence/p1/camera-vector-{a}-{b}.json',result)
    for r in results:
        print(r['trial'],r['render'],r['ge100_ms'],r['max_gap_ms'],r['excess_over_100_ms'],
            [(v['current_changes'],v['first_current_history_ms'],v['max_current_interval_ms']) for v in r['cycles']])
    return result

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('baseline',type=int);ap.add_argument('vector',type=int)
    x=ap.parse_args();compare(x.baseline,x.vector)
