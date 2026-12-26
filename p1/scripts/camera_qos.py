"""Compare separately booted, matched CPU-clock trials. No causal claim."""
import argparse,json,os
from snapshot import ROOT,check
from store_recovery import write_json
from store_root import POOL,matches_image
from store_camera import MEDIA
from pack_ram import P
from ios_images import digest
import camera_load,camera_latency

def manifest(tree):
    return {p.relative_to(tree).as_posix():(p.lstat().st_mode,os.readlink(p) if p.is_symlink()
            else digest(p) if p.is_file() else None) for p in tree.rglob('*')}

def match(a,b):
    keys=a.keys()|b.keys()
    check(MEDIA in a and MEDIA in b and a[MEDIA][0]==b[MEDIA][0] and
          {k for k in keys if a.get(k)!=b.get(k)}=={MEDIA},'unexpected boot-volume differences')

def summarize(n,doc,lat,load,h,display):
    check(lat['thread_cpu_time_measured'] and all(x['run']==doc['run'] for x in (lat,load,h,display)) and
          lat['callbacks']==display['callbacks'] and h['repeated_presentation'] and
          h['prelaunch_wait_s']==30 and doc['radio'],'invalid clocks or preview lifetime')
    classes=set();rows=[]
    for i,(r,s,u,v) in enumerate(zip(lat['cycles'],load['cycles'],h['cycles'],display['cycles']),1):
        check(all(x['cycle']==i and x['session']==r['session'] for x in (r,s,u,v)),'mixed cycles')
        w=r['worker']
        check(w['result']==0 and w['requested_class_observed'] and w['stable'] and w['measured'],'unconfirmed QoS')
        classes.add((w['previous'],w['requested'],w['current']))
        gaps=r['intervals']
        serial=[e['serial_wall_minus_cpu_us'] for e in gaps]
        screen=v['preview_display']
        rows.append(dict(cycle=i,callbacks=r['callbacks'],fps=r['callback_fps'],
            request_to_preview_ms=u['request_to_preview_ms'],ge100_ms=r['ge100_ms'],
            ge250_ms=r['ge250_ms'],max_gap_ms=r['max_gap_ms'],
            excess_over_100_ms=round(sum(e['span']-100000 for e in gaps)/1000,3),
            max_serial_wall_minus_cpu_us_in_long_intervals=max(serial,default=None),
            foreground_launch_notices=len(s['notices']),long_intervals_at_notices=len(s['overlaps']),
            main_max_ms=u['main_max_interval_ms'],screen_max_ms=screen['max_ms'],
            screen_ge250_ms=screen['ge250_ms'],missing_after_first=u['missed_after_first']))
    check(len(classes)==1 and len(rows)==3,'incomplete or mixed worker classes')
    before,request,current=classes.pop()
    return dict(trial=n,run=doc['run'],previous=before,requested=request,current=current,
        root_sha256=doc['root_sha256'],media_sha256=lat['media_sha256'],cycles=rows,callbacks=lat['callbacks'],
        ge100_ms=lat['ge100_ms'],ge250_ms=lat['ge250_ms'],max_gap_ms=lat['max_gap_ms'],
        excess_over_100_ms=round(sum(v['excess_over_100_ms'] for v in rows),3),
        main_max_ms=max(v['main_max_ms'] for v in rows),screen_max_ms=max(v['screen_max_ms'] for v in rows),
        missing_after_first=h['missing_after_first'],battery_c=[min(v['c'] for v in doc['radio']),max(v['c'] for v in doc['radio'])])

def compare(tests):
    check(len(tests)>=2 and len(set(tests))==len(tests),'different runs required')
    results=[];entries=None;params=None
    for n in tests:
        read=lambda key:json.loads((ROOT/f'evidence/p1/{key}-{n}.json').read_bytes())
        doc=read('ios')
        lat=camera_latency.collect(n)
        service=camera_load.collect(n)
        trial=P/f'out/validated/ios-{n}';image=trial/'root-camcycle.apfs'
        p=(doc['kernel_sha256'],(trial/'trial-args').read_bytes(),digest(trial/'loader.efi'))
        check(params is None or p==params,'different kernel, loader or trial parameters')
        params=p
        root=POOL/digest(image)
        check(matches_image(root,image) and b'P1sink:' not in (root/MEDIA).read_bytes(),'different observer')
        items=manifest(root)
        if entries is None:entries=items
        else:match(entries,items)
        results.append(summarize(n,doc,lat,service,read('camera-health'),read('camera-display')))
    check(len({r['previous'] for r in results})==1 and
          len({r['current'] for r in results})==len(results) and results[0]['requested']==0,'no independent baseline')
    record=dict(kernel_sha256=params[0],loader_sha256=params[2],entries=len(entries),
        only_changed_path=MEDIA,results=results,screen_pixels_measured=False,
        independent_boots=True,causal_attribution=False,clock_scope='serial statistics and controls only')
    write_json(ROOT/('evidence/p1/camera-qos-'+'-'.join(map(str,tests))+'.json'),record)
    for r in results:print(r['trial'],{k:r[k] for k in ('current','ge100_ms','ge250_ms','max_gap_ms',
        'excess_over_100_ms','main_max_ms','screen_max_ms','battery_c')})
    return record
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('trial',type=int,nargs='+')
    compare(p.parse_args().trial)
