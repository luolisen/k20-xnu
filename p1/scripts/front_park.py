"""Compare two non-driving AKM09970 reads on either side of a reported seating change.
Re-check the exact RAM input, intact USB evidence and both OEM XYZ implementations.
No raw position axes or calibration values leave the private store.
"""
import json,os,math,statistics,hashlib
from snapshot import ROOT,PRIVATE,check
from store_recovery import write_json
from pack_ram import unpack_xnup
import camera_cycles as cam,front_survey as survey,front_return as ret,front_device as fd
import hall_replay as vendor,front_press as press

PASSIVE={153:'20261220T123135Z',154:'20261220T124213Z'}
def rows(n,run=None):
    if run is None:run=PASSIVE[n]
    doc,k,sha=ret.read(n,run)
    h=doc['hall'];folder=PRIVATE/'runs'/run
    blob=(folder/'ios.xnup').read_bytes()
    args=unpack_xnup(blob)['cmdline'].rstrip(b'\0').split()
    check(h['level']==3 and h['completed'] and h['valid_sequence'] and h['restored'] and h['wia_match'] and
        h['powerdown'] and h['motor_command'] is False and h['samples']==8 and
        args.count(b'cam_hall=3')==1 and not any(x.startswith((b'cam_front_session=',b'p1_retract=',b'p1_cycle=',b'var_hfs=')) for x in args)
        and (folder/'hall-probe').read_text().strip()=='3','unexpected Hall request')
    items=[tuple(map(int,r)) for r in survey.INITIAL.findall(k)]
    check(k.count('p1hall-private:')==8 and [v[1] for v in items]==h['stamps_ms'] and
        k.count('p1hall: stage=3 ready=1 restore=1 motor=0')==k.count('p1hall: conversions=1 powerdown=1')==1
        and 'p1travel: leg=' not in k and 'p1front: cycle=' not in k,'incomplete or mixed position evidence')
    files=sorted(folder.glob('live-*.log'),key=lambda f:int(f.stem[5:]))
    check(files and all(f.resolve()==f and f.stat().st_mode&0o077==0 for f in files),'unsafe USB logs')
    match=next(b for b in cam.sequences(files) if b'p1hall: stage=3 ready=1 restore=1 motor=0' in b)
    check(survey.INITIAL.findall(k)==survey.INITIAL.findall(match.decode(errors='replace').replace('\r','')),'different USB and final observations')
    return survey.sequence(items),dict(trial=n,run=run,motor=False,restored=True,log_sha256=sha,
        payload_sha256=hashlib.sha256(blob).hexdigest(),kernel_sha256=doc['kernel_sha256'],root_sha256=doc['root_sha256'])
def analyse():
    table,witness,gap=ret.geometry()
    base=[v for k,v,q in press.observed(152) if k=='bottom_check']
    check(len(base)==40,'missing 152 references')
    reference=survey.centre(base[:32]);after=base[32:]
    uc=vendor.engine()
    models=[vendor.Replay(uc,name,table) for name in vendor.OBJECTS]
    def compare(values):
        def hits(kind,ref):
            count=0
            for v in values:
                pred=vendor.expected(table,kind,0,v,ref)
                check(all(m.run(kind,0,v,ref)==pred for m in models),'different decision from device firmware')
                count+=int(pred[0]==0)
            return count
        pos=[fd.project(table,witness,gap,v,True) for v in values]
        q=[v[0] for v in pos]
        return dict(count=len(q),valid=sum(v[1] for v in pos),zero=sum(v[3] for v in pos),top=sum(v[4] for v in pos),
                    q10=[min(q),max(q)],q10_mean=round(statistics.mean(q),2),
                    oem_bottom=hits('bottom',table[0]),oem_position_vs_139=hits('position',witness),
                    oem_position_vs_local_152=hits('position',reference),
                    distance_to_139_in_factory_intervals=round(math.sqrt(survey.d2(survey.centre(values),witness)/gap),4))
    before=compare(after)
    captures=[]
    for n in PASSIVE:
        samples,info=rows(n)
        captures.append(dict(**info,**compare(samples)))
    a,b=captures
    check(a['payload_sha256']==b['payload_sha256'] and all(v['count']==v['valid']==8 and not v['top'] for v in (before,a,b)),
          'different passive inputs or invalid samples')
    return dict(travel_152=before,passive=captures,firmware=list(vendor.OBJECTS),same_passive_payload=True,
        after_seating_matches_witness=bool(b['zero']==b['oem_position_vs_139']==8 and a['zero']<8 and not a['oem_position_vs_139']),
        limits=['The user reported a slight protrusion and then seating by hand. No pressure test was requested or instrumented.',
                'Q10 is a projection on the factory magnetic curve, not millimetres. Static offsets vary.',
                'The OEM bottom predicate alone accepts every sample including the earlier protruding state. No extra motor step was issued.'])
if __name__=='__main__':
    os.umask(0o077);r=analyse();write_json(ROOT/'evidence/p1/front-park-152-154.json',r)
    print('seated witness',r['after_seating_matches_witness'],[(x['trial'],x['q10'],x['zero'],x['oem_position_vs_139']) for x in r['passive']])
