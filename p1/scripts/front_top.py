"""Independent evidence for a DOWN-only full return after a missing DRDY.
No firmware axes, photographs or calibration data are exported.
"""
import hashlib,json,re
from snapshot import PRIVATE,ROOT,check
from pack_ram import S,P,unpack_xnup
from ios_images import digest
from store_recovery import write_json
import front_park as park,front_device as fd,front_return as ret,front_travel as tr
import camera_trap as logs,hall_replay as vendor,oem_lift as oem
PACKAGE='20261220T060914Z'
RISE='20261220T140148Z'
STATIC='20261220T140713Z'
M=re.compile(r'^p1return: from-top=1 setup=([01]) pre=(\d+) span=(\d+) top=([01]) down=([01]) park=([01]) release=([01])$',re.M)
END=re.compile(r'^p1hall: stage=14 ready=([01]) restore=([01]) motor=([01])$',re.M)

def observation():
    values,info=park.rows(166,STATIC)
    tx=unpack_xnup((PRIVATE/'runs'/RISE/'ios.xnup').read_bytes())
    saved=P/'out/validated/ios-165'
    report=json.loads((ROOT/'evidence/p1/ios-165.json').read_bytes())
    trace=json.loads((ROOT/'evidence/p1/front-interactive-165.json').read_bytes())
    parts=logs.read(RISE)
    check(trace['span_sha256']==[hashlib.sha256(b).hexdigest() for b in parts] and
        trace['run']==report['run']==RISE and report['complete_final_log'] and report['manual_return_verified'] and
        report['returned_store']['installed_slot_verified'] and not report['kernel_panic_in_received_log'] and
        report['installed_source']['data']=='ram' and report['installed_source']['package']==PACKAGE and
        tx['kernel']==(saved/'kernel.macho').read_bytes() and tx['ramdisk']==(saved/'root-camfront.apfs').read_bytes() and
        digest(saved/'kernel.macho')==report['kernel_sha256']==info['kernel_sha256'] and
        digest(saved/'root-camfront.apfs')==report['root_sha256'] and
        all(tx['cmdline'].rstrip(b'\0').split().count(k)==1 for k in (b'ufs_write=0',b'cam_front_session=1')),
        'unverified preceding camera test')
    texts=[b.decode(errors='replace').replace('\r','') for b in parts]
    legs=[a for t in texts for a in fd.motor(t)]
    check(len(legs)==1 and sum(t.count('p1hall: no fresh falling edge armed=0 level=0') for t in texts)==1 and
        sum(t.count('Raphael sensor 2 selection failed') for t in texts)==1 and
        not any('p1travel: leg=1' in t or 'raphael-front: selected sensor=2' in t for t in texts),'unexpected motion')
    a=legs[0];c=a['control'];p=a['position']
    check(a['cycle']==a['setup']==a['release']==a['fault']==1 and not (a['leg'] or a['up'] or a['moved']) and
        a['before']['zero']==a['before']['count']==32 and c['command']==c['pwm']==c['off']==c['low']==p['restored']==1 and
        c['duration_us']==820032 and c['cutoff']==c['early_limit']==p['after']==p['endpoint']==0 and
        p['fault']==14 and p['samples']==p['valid']==a['projections_verified']==80 and
        p['last_q10']==p['best_q10']==a['progress_q10'][-1]==8626,'unexpected rise or endpoint fault')
    tab,base,gap=ret.geometry()
    uc=vendor.engine()
    models=[vendor.Replay(uc,n,tab) for n in vendor.OBJECTS]
    qs=[]
    for v in values:
        q,valid,direct,zero,top=fd.project(tab,base,gap,v,False)
        pred=vendor.expected(tab,'top',9,v,tab[8])
        check(valid and direct and not zero and top and pred[0]==0 and
            all(m.run('top',9,v,tab[8])==pred for m in models) and abs(q-p['last_q10'])<=128,
            'not at the observed top')
        qs.append(q)
    check(len(qs)==8 and max(qs)-min(qs)<=24 and len(set(values))>1,'unstable raised position')
    return dict(rise=RISE,control=c,position=p,verified_motion=80,pre_zero=32,preview=False,
        cause='No fresh high-to-low DRDY after power off. Sensor 2 selection failed.',
        stationary=info,top=len(qs),range_q10=[min(qs),max(qs)],firmware=list(vendor.OBJECTS),
        user_observation='Fully raised, top clear. Rear view remained on screen.',
        scope='A new kernel must independently verify 32 + 8 fresh top positions before one DOWN leg.')
def inputs():
    oem.full_inputs()
    data=observation()
    k=(S/'build/artifacts/kernel.macho').read_bytes()
    check(all(x in k for x in (b'p1_from_top',b'p1return: from-top=1',b'p1hall: cleared pending DRDY',
        b'p1hall: stage=14 ready=')),'missing full return driver')
    write_json(ROOT/'evidence/p1/front-top-165-166.json',data)
    return data

def args(cmd,dest,small):
    import ram
    tokens=cmd.split()
    canonical=ram.adaptive_args(ram.ios_args(0,7,small,'panel',False,0,5,3,False,False,0,0,False,2)).split()
    src=json.loads((dest/'from-store.json').read_bytes())
    check(small.name=='root-device.apfs' and src['package']==PACKAGE and src['data']=='ram' and src['slot']==1 and
        (dest/'from-top').resolve()==dest/'from-top' and (dest/'from-top').read_bytes()==b'166\n' and
        (dest/'rtc-boot').is_file() and (dest/'adaptive-power').is_file() and
        not any((dest/x).exists() for x in ('retract-only','front-cycle','ram-join','use-var','lab.map','audio-probe',
            'hall-watch','kernel-from-store','slim-probe','front-preview','rear-warmup')) and
        tokens and re.fullmatch(r'epoch=\d+',tokens[0]) and tokens[1:]==canonical[1:]+['cam_hall=14'],
        'different or mixed top-only request')
    return cmd+' p1_from_top=1'

def result(t):
    mark=tr.fields(M,'setup pre span top down park release',t)
    ctrl=tr.fields(tr.CTRL,'leg command pwm edges power_us wake_us first_us high_us brake_us duration_us cutoff early_limit off low',t)
    pos=tr.fields(tr.POS,'leg samples valid best_q10 last_q10 after span endpoint post_q10 restored fault',t)
    report=dict(passed=False,waveform=oem.waveform(t),complete=False)
    if not len(ctrl)==len(pos)==len(mark)==1:return report
    c,p,m=ctrl[0],pos[0],mark[0]
    groups=tr.receive(tr.GROUP,t);motion=tr.receive(tr.SAMPLE,t)
    tab,base,gap=ret.geometry()
    quiet=[]
    for g in (1,2,3):
        rows=[a for a in groups if a[0]==g]
        vs=[a[2:] for a in rows]
        loc=[fd.project(tab,base,gap,v,g==3) for v in vs]
        q=[v[0] for v in loc]
        quiet.append(dict(group=g,n=len(vs),distinct=len(set(vs)),top=sum(v[4] for v in loc),
            zero=sum(v[3] for v in loc),direct=sum(v[2] for v in loc),
            ordered=[a[1] for a in rows]==list(range(len(rows))),
            stable=all(1024*sum((a-b)**2 for a,b in zip(v,vs[0]))<gap and
                max(abs(a-b) for a,b in zip(v,vs[0]))<510 for v in vs),
            mean_q10=(sum(q)+len(q)//2)//len(q) if q else None,span=max(q)-min(q) if q else None))
    a,b,z=quiet
    positions=[fd.project(tab,base,gap,v[3:6],True) for v in motion]
    q=[v[0] for v in positions];us=[v[2] for v in motion]
    verified=sum(v[1] and r[6]==v[0] for v,r in zip(positions,motion))
    report.update(complete=True,summary=m,control=c,position=p,checks=quiet,projections_verified=verified,
        sample_us=us,progress_q10=q,cleared=t.count('p1hall: cleared pending DRDY'))
    if not q or not all(v['n'] for v in quiet):return report
    best=b['mean_q10'];direction=True
    for val in q:
        direction &= val-best<=144
        best=min(best,val)
    report['passed']=bool(tr.unambiguous(t,(tr.CTRL,tr.POS,tr.SAMPLE,tr.GROUP,M,END,oem.STAGES,oem.GATES)) and
        t.count('p1return:')==1 and t.count('p1travel: leg=')==2 and t.count('p1hall: stage=14 ')==1 and
        tr.receive(END,t)==[(1,1,1)] and m['setup']==m['top']==m['down']==m['park']==m['release']==1 and
        m['pre']==32 and m['span']==a['span'] and len(groups)==48 and
        all(r['ordered'] and r['stable'] and r['distinct']>1 and r['n']==r['direct']==n and r['span']<=24
            for r,n in zip(quiet,(32,8,8))) and a['top']==32 and b['top']==z['zero']==8 and
        abs(a['mean_q10']-b['mean_q10'])<=128 and z['mean_q10']==p['post_q10'] and z['span']==p['span'] and
        report['waveform']['passed'] and c['leg']==p['leg']==1 and c['command']==c['pwm']==c['off']==c['low']==1 and
        c['edges']==3 and not c['cutoff'] and not c['early_limit'] and 825000<=c['duration_us']<=827500 and
        all(1000<=c[k]<=1600 for k in ('power_us','wake_us')) and 0<c['first_us']<=5000 and
        50000<=c['high_us']<=53000 and 775000<=c['brake_us']<=778000 and 0<=c['duration_us']-us[-1]<=18000 and
        p['samples']==p['valid']==verified==len(q) and p['endpoint']==p['restored']==1 and p['after']==8 and not p['fault'] and
        [r[:2] for r in motion]==[(1,i) for i in range(len(q))] and 0<us[0]<=18000 and
        all(4500<=y-x<=18000 for x,y in zip(us,us[1:])) and all(abs(y-x)<=1024 for x,y in zip([b['mean_q10']]+q,q)) and
        direction and p['best_q10']==best and p['last_q10']==q[-1] and len({v//1024 for v in q})>=9 and
        not any(x in t for x in ('S5K3T2 real ID','p1pilot:','panic(cpu','p1hall: rejected','p1front: cycle=',
            'p1travel: ready=','p1travel-private: parked=','p1hall: no fresh')))
    return report
if __name__=='__main__':print(inputs())
