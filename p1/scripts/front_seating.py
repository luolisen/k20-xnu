"""Compare two full returns with passive observations before/after manual seating.
No motor requests. Retain only aggregate positions and authenticated trace digests.
"""
import hashlib,json,os,statistics,struct
from snapshot import ROOT,check
from store_recovery import write_json
import camera_trap as logs,front_device as fd,front_park as park,front_return as ret
import front_survey as survey,front_travel as travel,hall_inputs as inputs,hall_replay as vendor

PAIRS={152:((153,park.PASSIVE[153]),(154,park.PASSIVE[154])),
       168:((169,'20261220T142200Z'),(170,'20261220T142814Z'))}

def firmware():
    # The success branches report event 13 and clear retry state. A retry
    # message (4,9) is only reachable from 5858 if the result is negative.
    name='mi.motor.daemon.so'
    blob=(inputs.D/name).read_bytes()
    segs=vendor.layout(name,blob)
    def word(pc):
        b,=[data[pc-va:pc-va+4] for va,_,data,x in segs if x and va<=pc<va+len(data)]
        return int.from_bytes(b,'little')
    def target(pc):
        x=word(pc)
        check(x&0xfff8001f==0x37f80000,'expected tbnz w0, #31')
        return pc+((x>>5)&0x3fff)*4
    check(all(word(at)==0x94000000|((0x9180-at)//4) for at in (0x5854,0x5a34)) and
          [target(pc) for pc in (0x5858,0x5a38)]==[0x5df4,0x5afc] and
          word(0x58a8)==0x528001a0 and word(0x5a64)==0x528001a9 and
          struct.unpack_from('<II',blob,0x1c00)==(4,9),'unexpected firmware decision')
    return dict(daemon_sha256=inputs.FW[name],success_status=13,negative_branch=['0x5df4','0x5afc'])

def groups(n):
    doc=json.loads((ROOT/f'evidence/p1/front-interactive-{n}.json').read_bytes())
    parts=logs.read(doc['run'])
    check(doc['trial']==n and doc['uninterrupted_log'] and len(parts)==1 and
          [hashlib.sha256(x).hexdigest() for x in parts]==doc['span_sha256'],'different USB stream')
    t=parts[0].decode(errors='replace').replace('\r','')
    legs=fd.motor(t)
    check(legs and [(v['cycle'],v['leg']) for v in legs]==[(i,j) for i in range(1,doc['cycles']+1) for j in (0,1)]
          and all(v['passed'] for v in legs[:-1]),'incomplete preceding legs')
    end=legs[-1];p=end['position'];c=end['control']
    check(end['fault']==1 and p['fault']==14 and not p['endpoint'] and
          c['off']==c['low']==p['restored']==end['release']==c['command']==c['pwm']==1 and
          not (c['cutoff'] or c['early_limit']) and c['edges']==3 and 825000<=c['duration_us']<=827500 and
          end['projections_verified']==p['samples']==p['valid']==81 and end['after']['count']==8 and
          end['after']['stable'] and end['after']['ordered'],'unexpected full return')
    marks=list(fd.MOTOR.finditer(t))
    def group(idx,key,count):
        rows=[r for r in travel.receive(travel.GROUP,t[marks[idx].end():marks[idx+1].start() if idx!=-1 else len(t)]) if r[0]==key]
        check([r[1] for r in rows]==list(range(count)),'static position order')
        return [r[2:] for r in rows]
    return group(-2,0,32),group(-1,3,8),dict(trial=n,run=doc['run'],span_sha256=doc['span_sha256'][0],
        duration_us=c['duration_us'],power_off=True,valid_samples=p['valid'],last_six_q10=end['progress_q10'][-6:])

def analyse():
    table,witness,gap=ret.geometry()
    uc=vendor.engine()
    models=[vendor.Replay(uc,name,table) for name in vendor.OBJECTS]
    records=[]
    for n,pair in PAIRS.items():
        start,finish,info=groups(n)
        local=survey.centre(start)
        def measure(vs):
            pos=[fd.project(table,witness,gap,v,True) for v in vs]
            check(all(v[1] and v[2] and not v[4] for v in pos),'invalid position')
            q=[v[0] for v in pos]
            def hits(kind,ref):
                count=0
                for v in vs:
                    expected=vendor.expected(table,kind,0,v,ref)
                    check(all(m.run(kind,0,v,ref)==expected for m in models),'OEM replay mismatch')
                    count+=expected[0]==0
                return count
            return dict(samples=len(vs),q10=[min(q),max(q)],mean_q10=round(statistics.mean(q),3),
                nearest_zero=sum(v[3] for v in pos),oem_bottom=hits('bottom',table[0]),
                position_vs_139=hits('position',witness),position_vs_local=hits('position',local))
        passive=[]
        for trial,run in pair:
            values,src=park.rows(trial,run)
            passive.append(dict(**src,**measure(values)))
        a,b=passive
        check(a['payload_sha256']==b['payload_sha256'] and a['samples']==b['samples']==8,'different read-only boots')
        records.append(dict(**info,prior=measure(start),settled=measure(finish),passive=passive,
            shift_q10=round(b['mean_q10']-a['mean_q10'],3),
            distinct_from_seated=bool(a['q10'][0]>b['q10'][1] and a['position_vs_139']==0 and b['position_vs_139']==8),
            oem_bottom_accepts_both=a['oem_bottom']==b['oem_bottom']==8))
    return dict(firmware=firmware(),models=list(vendor.OBJECTS),pairs=records,motor_requests=0,
        limits=['Both slight protrusions and manual seating were user observations. No pressure was commanded.',
                'The projection is magnetic, not a physical height. The OEM bottom result alone does not distinguish these pairs.',
                'Only the two bottom-result branches were checked. Other daemon state and retry paths were not emulated.'])

if __name__=='__main__':
    os.umask(0o077)
    data=analyse()
    write_json(ROOT/'evidence/p1/front-seating-170.json',data)
    for row in data['pairs']:
        print(row['trial'],row['settled']['q10'],[(p['trial'],p['q10'],p['nearest_zero'],p['position_vs_139']) for p in row['passive']],row['shift_q10'])
