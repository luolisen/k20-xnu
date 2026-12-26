"""Replay this handset's interrupted retraction and the independent OEM checks.
The repair entry can only retract. It cannot open a stream or initiate a rise.
"""
import json,math,re,struct,statistics
from snapshot import PRIVATE,ROOT,check
from ios_images import digest
from pack_ram import S,P,unpack_xnup
import front_travel as ft,front_survey as survey,oem_lift as oem,hall_replay as hal
from store_recovery import write_json
R142='20261220T110035Z'
R143='20261220T110447Z'
def read(n,run):
    report=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    source=PRIVATE/'runs'/run
    k=source/'kernel.log'
    data=unpack_xnup((source/'ios.xnup').read_bytes())
    saved=P/f'out/validated/ios-{n}'
    check(report['run']==run and report['manual_return_verified'] and report['complete_final_log'] and
          not report['kernel_panic_in_received_log'] and report['returned_store']['installed_slot_verified'] and
          report['installed_source']['data']=='ram' and data['kernel']==(saved/'kernel.macho').read_bytes() and
          data['ramdisk']==(saved/'root-device.apfs').read_bytes() and
          report['kernel_sha256']==digest(saved/'kernel.macho') and
          report['root_sha256']==digest(saved/'root-device.apfs') and
          b'ufs_write=0' in data['cmdline'].rstrip(b'\0').split(),'unexpected travel observation')
    return report,k.read_text(errors='replace'),digest(k)

def geometry():
    tab=list(struct.iter_unpack('<3h',survey.packet()[8:-4]))
    t=tab[:10]
    return t,tab[10],min(survey.d2(x,y) for i,x in enumerate(t) for y in t[:i])

def point(t,base,gap,v):
    raw,err,q=survey.locate(t,v)
    z=survey.locate(t,base)
    if v[2]<0 and err*16<=9*gap and q<=2048 and z[0]==0 and z[1]*16<=9*gap:
        home=raw==0 and any(max(abs(x-y) for x,y in zip(v,r))<510 for r in (base,t[0]))
        return max(0,q-z[2]),True,home,True
    shifted=[x-y+z for x,y,z in zip(v,base,t[0])]
    idx,e,q=survey.locate(t,shifted)
    ok=bool(16*e<=9*gap and any(v) and any(shifted) and all(-32768<=x<=32767 for x in shifted))
    home=ok and v[2]<0 and idx==0 and q<224 and 16*survey.d2(v,base)<gap and max(abs(x-y) for x,y in zip(v,base))<510
    return q,ok,home,False

def interruption():
    a,x,ha=read(142,R142);b,y,hb=read(143,R143)
    h=a['hall']['travel']
    check(h==ft.analyse(x) and h['command_matches'] and h['waveform']['passed'] and h['independent_rest']
          and h['summary']==dict(ready=1,pre=32,span=11,top=1,shot=1,retain=0,park=0,release=1,ok=0)
          and h['legs'][0]['fault']==0 and h['legs'][1]['fault']==7 and h['legs'][1]['duration_us']==723281
          and all(u['restored'] and u['off'] and u['low'] for u in h['legs']) and
          a['front_restore_verified'] and a['front_id_3142_match'] and a['front_dma'][0]['frames']==8 and
          b['hall']['valid_sequence'] and b['hall']['restored'] and not b['hall']['motor_command'] and
          a['kernel_sha256']==b['kernel_sha256'] and a['root_sha256']==b['root_sha256'],'different interrupted cycle')
    observed=survey.sequence([tuple(map(int,r)) for r in survey.INITIAL.findall(y)])
    tab,base,gap=geometry()
    rest,=ft.receive(ft.BASE,x)
    rows=ft.receive(ft.SAMPLE,x)
    down=[v for v in rows if v[0]==1];up=[v for v in rows if v[0]==0]
    after,=[v[2:] for v in ft.receive(ft.GROUP,x) if v[0]==3]
    check(len(down)==71 and len(up)==80 and [v[1] for v in down]==list(range(71)) and
          up[16][2]==172262 and survey.locate(tab,up[15][3:-1])[2]<1536<=survey.locate(tab,up[16][3:-1])[2],
          'unexpected position band')
    feedback=[point(tab,rest,gap,v[3:-1]) for v in down]
    check(all(v[1] and not v[2] for v in feedback) and all(-1024<=v[0]-u[0]<=144 for u,v in zip(feedback,feedback[1:])),
          'invalid return trajectory')
    def location(v):
        i,e,q=survey.locate(tab,v)
        shift=survey.locate(tab,[x-y+z for x,y,z in zip(v,rest,tab[0])])
        return dict(nearest=i,factory_q10=q,factory_error_over_gap=round(math.sqrt(e/gap),5),
                    shifted_error_over_gap=round(math.sqrt(shift[1]/gap),5),
                    valid_origin=bool(i==1 and 1024<=q<1536 and 4*e<gap and v[2]<0 and survey.d2(v,base)>gap))
    locations=[location(v) for v in observed]
    check(all(r['valid_origin'] for r in locations) and location(after)['valid_origin'],'position outside observed band')
    uc=hal.engine();engines=[hal.Replay(uc,name,tab) for name in hal.OBJECTS]
    def replay(kind,ref,v):
        vals=[m.run(kind,0,v,ref) for m in engines]
        check(vals[0]==vals[1]==hal.expected(tab,kind,0,v,ref),'OEM check mismatch')
        return vals[0][0]==0
    totals=dict(bottom=sum(replay('bottom',tab[0],v) for v in observed),
               position_zero=sum(replay('position',base,v) for v in observed),
               factory_zero=sum(replay('position',tab[0],v) for v in observed))
    check(totals==dict(bottom=8,position_zero=0,factory_zero=0),'unexpected OEM decisions')
    record=dict(runs=[R142,R143],kernel_log_sha256=[ha,hb],previous_cut=location(down[-1][3:-1]),after=location(after),
        passive=dict(samples=len(observed),motor=False,range_q10=[min(i['factory_q10'] for i in locations),
            max(i['factory_q10'] for i in locations)],oem=totals,models=list(hal.OBJECTS)),
        reprojected_return_samples=len(feedback),accepted_by_factory_lower_branch=sum(p[3] for p in feedback),
        first_outbound_crossing_us=up[16][2],one_way_limit_us=172000,
        provenance=oem.lift.provenance()['static_exports'],
        scope='User confirmed a protruding module. OEM bottom test alone accepted all eight. Position zero accepted none. No movement in 143.')
    return record
def inputs():
    oem.full_inputs()
    d=interruption()
    k=(S/'build/artifacts/kernel.macho').read_bytes()
    check(b'p1_retract' in k and b'p1return: factory-low=1 resume=1' in k,'missing return-only kernel')
    write_json(ROOT/'evidence/p1/front-interruption-142-143.json',d)
    return d
def args(cmd,dest,small):
    parts=cmd.split()
    check(small.name=='root-device.apfs' and (dest/'from-store.json').is_file() and
          (dest/'retract-only').read_bytes()==b'143\n' and
          not any((dest/k).exists() for k in ('use-var','front-cycle','ram-join','hall-watch','audio-probe','kernel-from-store')) and
          all(parts.count(x)==1 for x in ('cam=5','cam_session=1','cam_hall=13','modem=0','adsp=0','ufs_write=0','p1_rmtfs=1')) and
          not any(x.startswith(('p1_cycle','cam_front','p1_retract','p1_bus=','loader_return_after=','p1_join=')) for x in parts),
          'invalid interrupted-retraction mode')
    return cmd+' p1_retract=143'

def result(t):
    ctrl=ft.fields(ft.CTRL,'leg command pwm edges power_us wake_us first_us high_us brake_us duration_us cutoff early_limit off low',t)
    pos=ft.fields(ft.POS,'leg samples valid best_q10 last_q10 after span endpoint post_q10 restored fault',t)
    mark=ft.fields(re.compile(r'^p1return: factory-low=1 resume=1 pre=(\d+) span=(\d+) park=([01]) release=([01])$',re.M),
                   'pre span park release',t)
    end=ft.receive(re.compile(r'^p1hall: stage=13 ready=([01]) restore=([01]) motor=([01])$',re.M),t)
    report=dict(passed=False,waveform=oem.waveform(t),complete=False)
    if not len(ctrl)==len(pos)==len(mark)==len(end)==1:return report
    c,p,m=ctrl[0],pos[0],mark[0]
    tab,base,gap=geometry()
    groups=ft.receive(ft.GROUP,t);motion=ft.receive(ft.SAMPLE,t)
    before=[x for x in groups if x[0]==2];after=[x for x in groups if x[0]==3]
    def points(rows):
        values=[x[2:] for x in rows]
        facts=[point(tab,base,gap,v) for v in values]
        q=[survey.locate(tab,v)[2] for v in values]
        return dict(n=len(values),unique=len(set(values)),in_order=[v[1] for v in rows]==list(range(len(rows))),
            factory_q10=[min(q),max(q)] if q else [],strict_zero=sum(r[2] for r in facts),valid=sum(r[1] for r in facts),
            measured_zero=sum(hal.expected(tab,'position',0,v,base)[0]==0 for v in values),
            factory_zero=sum(hal.expected(tab,'position',0,v,tab[0])[0]==0 for v in values),
            near_origin=sum(i==1 and 1024<=z<1536 and e*4<gap and v[2]<0 and survey.d2(v,base)>gap
                for v in values for i,e,z in [survey.locate(tab,v)]))
    first,last=points(before),points(after)
    traj=[point(tab,base,gap,r[3:6]) for r in motion]
    verified=sum(v[1] and v[0]==r[6] for r,v in zip(motion,traj))
    report.update(complete=True,control=c,position=p,summary=m,before=first,after=last,
        measured_q10=[v[0] for v in traj],sample_us=[r[2] for r in motion],verified=verified,
        fault=ft.FAULTS[p['fault']] if p['fault']<len(ft.FAULTS) else 'unknown')
    report['passed']=bool(ft.unambiguous(t,(ft.CTRL,ft.POS,ft.SAMPLE,ft.GROUP,ft.END,ft.BASE,ft.SUMMARY,
        oem.STAGES,oem.GATES)) and t.count('p1return:')==1 and t.count('p1hall: stage=13 ')==1 and end==[(1,1,1)] and m['pre']==32 and m['span']<=24 and m['park']==m['release']==1 and
        report['waveform']['passed'] and c['leg']==p['leg']==1 and c['command']==c['pwm']==c['off']==c['low']==1 and
        c['edges']==3 and c['cutoff']==0 and c['early_limit']==1 and 0<c['duration_us']<=172000 and
        all(1000<=c[k]<=1600 for k in ('power_us','wake_us')) and 0<c['first_us']<=5000 and
        p['samples']==p['valid']==verified==len(motion)>1 and p['endpoint']==p['restored']==1 and not p['fault'] and
        [r[:2] for r in motion]==[(1,i) for i in range(len(motion))] and all(4500<=b[2]-a[2]<=18000 for a,b in zip(motion,motion[1:]))
        and 50000<=c['high_us']<=53000 and not c['brake_us'] and 0<=c['duration_us']-motion[-1][2]<=2500
        and all(-1024<=b[0]-a[0]<=144 for a,b in zip(traj,traj[1:])) and p['best_q10']==min(v[0] for v in traj)
        and p['last_q10']==traj[-1][0] and traj[-1][2] and all(not z[2] for z in traj[:-1]) and first['n']==first['near_origin']==32 and
        first['in_order'] and first['unique']>1 and not first['strict_zero'] and last['n']==last['strict_zero']==p['after']==8 and
        last['in_order'] and last['unique']>1 and len(groups)==40 and not ft.SUMMARY.search(t) and
        not any(x in t for x in ('S5K3T2 real ID','p1pilot:','panic(cpu','p1hall: rejected')))
    return report

if __name__=='__main__':
    print(json.dumps(interruption(),indent=2))
