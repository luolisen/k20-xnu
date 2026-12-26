"""Verify paired shadow statistics from one uninterrupted camera history.
No frame, location, calibration or user content is exported.
"""
import argparse, json, re
from statistics import median
from snapshot import ROOT,PRIVATE,check
from store_recovery import write_json
import field_link as link

DARK=re.compile(r'^hakios: camera: P1dark: seq=(\d+) k=(\d+) mix=(\d+) n=(\d+) y=(\d+)/(\d+) c=(\d+)/(\d+) hi=(\d+)/(\d+) max=(\d+)/(\d+)$',re.M)
FIELDS='seq knee mix pixels y_ref y_out c_ref c_out hi_ref hi_out peak_ref peak_out'.split()
HOLD=re.compile(r'^hakios: camera: Raphael AE hold: seq=(\d+) actual=(\d+)/(\d+) asked=(\d+)/(\d+) mean=(\d+\.\d+) bright=(\d+\.\d+)$',re.M)
CONTROL=re.compile(r'^hakios: camera: Raphael AE: seq=(\d+) actual=(\d+)/(\d+)/(\d+) request=(\d+)/(\d+)/(\d+) accepted=([01]) mean=(\d+\.\d+) bright=(\d+\.\d+)$',re.M)

def analyse(t):
    samples=[]
    for m in DARK.finditer(t):
        v=dict(zip(FIELDS,map(int,m.groups())))
        n=v['pixels']
        check(v['seq']>0 and (not samples or v['seq']>samples[-1]['seq']) and 2<=v['knee']<=9
              and 0<=v['mix']<=1000 and n%20==0 and 20<=n<=19200,'invalid shadow sampling header')
        for kind in ['ref','out']:
            y,uv,hi,peak=(v[k+'_'+kind] for k in ['y','c','hi','peak'])
            check(peak<=255 and peak<=y<=n*peak and uv<=n*64 and hi<=n and
                  (peak>16)==bool(hi) and hi*17<=y<=hi*peak+(n-hi)*16,'invalid shadow aggregates')
        samples.append(v)
    check(len(samples)==t.count('P1dark:') and samples,'missing, split or repeated shadow pairs')
    holds=[]
    for m in HOLD.finditer(t):
        seq,a,g,x,y=map(int,m.groups()[:5])
        check(seq>0 and a and g and x and y,'invalid exposure telemetry')
        holds.append((seq,a==x and g==y,float(m[6])))
    writes=list(CONTROL.finditer(t))
    check(all(m[8]=='1' for m in writes),'rejected exposure request')
    full=[v for v in samples if v['mix']==1000]
    def group(rows):
        if not rows:return {'samples':0}
        return dict(samples=len(rows),first_seq=rows[0]['seq'],last_seq=rows[-1]['seq'],
            pixels=sum(v['pixels'] for v in rows),totals={k:sum(x[k] for x in rows) for k in FIELDS[4:10]},
            median_counts={k:median(x[k] for x in rows) for k in FIELDS[8:]})
    # Independently logged AE frames after a full-strength sample, not a
    # claim about the instant when a physical obstruction was removed.
    bright=[(seq,mean) for seq,_,mean in holds if full and seq>full[0]['seq'] and mean>=5]
    return dict(pairs=samples,full_strength=group(full),partial_strength=group([v for v in samples if v['mix']<1000]),
        exposure=dict(holds=len(holds),matching_actual=sum(x[1] for x in holds),commands=len(writes),
        incomplete_holds=t.count('Raphael AE hold:')-len(holds),incomplete_commands=t.count('Raphael AE:')-len(writes),
        first_brighter_hold=bright[0] if bright else None),
        scope='Five spaced pairs of output rows. Reference has only the shadow filter disabled. Samples are not whole frames. Mix is an ISP coefficient, not a physical cover measurement. AE holds omit malformed rows. No optical sharpness or night-scene claim.')

def report(n):
    doc=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    run=PRIVATE/'runs'/doc['run']
    check(doc['manual_return_verified'] and doc['returned_store']['installed_slot_verified'] and
          doc['installed_source']['data']=='ram' and not doc['kernel_panic_in_received_log'],'unexpected session')
    text,c=link.continuous(link.reads(PRIVATE/'observations'/str(n)/'log',run))
    check(c['entire_live_history'],'USB coverage gap')
    data=dict(trial=n,run=run.name,kernel_sha256=doc['kernel_sha256'],root_sha256=doc['root_sha256'],
              coverage=c,**analyse(text))
    write_json(ROOT/f'evidence/p1/camera-dark-{n}.json',data)
    return data
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('trial',type=int)
    d=report(ap.parse_args().trial)
    print({k:d[k] for k in ('full_strength','partial_strength','exposure')})
