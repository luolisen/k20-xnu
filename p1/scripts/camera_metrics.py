"""Report unique samples from marked Camera.app sessions, never any pixels."""
import argparse, json, re, statistics
from snapshot import ROOT,PRIVATE,check
from store_recovery import write_json
from camera_cycles import sequences,auxiliary_sessions

def distribution(v):
    v=sorted(v)
    if not v:return None
    return {'samples':len(v),'median_ms':round(statistics.median(v),3),
            'p95_ms':v[(95*len(v)+99)//100-1],'max_ms':v[-1]}

def metrics(d,doc):
    runs=doc['camera_cycles']
    check(runs['all_cycles_verified'] and not runs['errors'] and not runs['saved_framebuffers'],'incomplete preview')
    parts=[b.decode('utf-8','replace').replace('\r','') for b in sequences(sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:])))]
    if (d/'kernel.log').exists():parts.append((d/'kernel.log').read_text(errors='replace'))
    raw={};render={};stats={};lsc={};hold={}
    def put(table,k,v):
        check(k not in table or table[k]==v,'conflicting repeated timing')
        table[k]=v
    for r in runs['cycles']:
        i=r['cycle'];sid=r['session']
        for t in parts:
            start=f'argv[1] = K20-P1-camera-open-{i}'
            if start not in t:continue
            seg=t.split(start,1)[1].split('argv[1] = K20-P1-camera-',1)[0]
            marker=f'raphael-camera: session={sid} start=1'
            if marker not in seg:continue
            seg=seg.split(marker,1)[1].split('raphael-camera: session='+str(sid)+' end ',1)[0]
            for row in re.findall(r'raphael-camera: read phases seq=(\d+) wait=(\d+) cache=(\d+) content=(\d+) copy=(\d+) ms',seg):
                put(raw,(i,int(row[0])),tuple(map(int,row[1:])))
            for row in re.findall(r'Raphael delivery enter: frame=(\d+) output=PrimaryScaler graph=1 pool=([0-9.]+) ms render=([0-9.]+) ms',seg):
                put(render,(i,int(row[0])),tuple(map(float,row[1:])))
            for row in re.findall(r'Raphael frame timing: sequence=(\d+) read=([0-9.]+) stats=([0-9.]+) control=([0-9.]+) metadata=([0-9.]+) lock-wait=([0-9.]+) outputs=([0-9.]+) total=([0-9.]+) ms graph=1 delivered=(\d+)',seg):
                put(stats,(i,int(row[0])),tuple(map(float,row[1:])))
            for row in re.findall(r'raphael-camera: session='+str(sid)+r' completed=(\d+) delivered=\d+ elapsed=\d+ ms gain=(\d+) lines=(\d+) frame-lines=(\d+)',seg):
                put(hold,(i,int(row[0])),tuple(map(int,row[1:])))
    check(len(raw)>0 and len(render)>0 and len(stats)>0 and len(hold)>0,'incomplete sample counters')
    warm=[v for v in stats.values() if v[-1]>8]
    first=[v for v in stats.values() if v[-1]==1]
    return dict(run=d.name,kernel=doc['kernel_sha256'],root=doc['root_sha256'],
       camera_cycles=len(runs['cycles']),calibrated=runs['tuned_each_cycle'],
       auxiliary_sessions=auxiliary_sessions(parts,{r['session'] for r in runs['cycles']}),
       primary_callbacks=sum(r['callbacks'] for r in runs['cycles']),
       raw_checks={key:distribution([v[j] for v in raw.values()]) for j,key in enumerate(('wait','cache','content','copy'))},
       warm_graph={key:distribution([v[j] for v in warm]) for j,key in enumerate(('read','stats','control','metadata','lock','outputs','total'))},
       first_frame_work_ms=[v[6] for v in first],render=distribution([r[1] for r in render.values()]),
       sampled_exposures=[dict(gain=g,lines=l,frame_lines=f) for g,l,f in sorted(set(hold.values()))],
       gap_statistics_complete=runs['gap_statistics_complete'],
       callback_intervals=sum(r['callbacks']-1 for r in runs['cycles']),
       ge100_ms=sum(r['gaps_ge100_ms'] for r in runs['cycles']) if runs['gap_statistics_complete'] else None,
       ge250_ms=sum(r['gaps_ge250_ms'] for r in runs['cycles']) if runs['gap_statistics_complete'] else None)
def collect(n):
    doc=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_text())
    check(re.fullmatch(r'\d{8}T\d{6}Z',doc['run']) and doc['returned_store']['installed_slot_verified'],'wrong boot')
    row=metrics(PRIVATE/'runs'/doc['run'],doc)
    write_json(ROOT/f'evidence/p1/camera-timings-{n}.json',row)
    print(n,row['primary_callbacks'],row['raw_checks']['content'],row['render'],row['first_frame_work_ms'],row['ge100_ms'],row['ge250_ms'])
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('trial',nargs='+',type=int)
    for n in ap.parse_args().trial:collect(n)
