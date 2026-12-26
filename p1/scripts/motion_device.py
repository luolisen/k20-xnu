"""Keep SSC, quality, HID and native framework observations separate."""
import re
from snapshot import check
from sensor_rpc_device import fields
from ssc_device import NAMES
PHYSICAL=('accel','gyro','mag','ambient_light','proximity')
def parse(text,link,limit=1400,*,unobserved=None):
    checkpoints=[0,120,*range(200,limit,200)]
    if unobserved is not None:
        first,last=unobserved
        check('service' in link and 200<first<=last<limit and first%200==last%200==0,
              'invalid missing checkpoint range')
        checkpoints=[v for v in checkpoints if not first<=v<=last]
    quality={};cal={};ticks=[];refusals=None
    sensors=link['ssc']['streams'];fs=link['rpc']['registry']
    for line in text.splitlines():
        if 'P1motion:' in line:
            v=fields(line,'P1motion','tick accel gyro mag light prox gcal mcal')
            check(v['tick'] in checkpoints and
                  (not ticks or (v['tick']>ticks[-1]['tick'] and all(v[k]>=ticks[-1][k] for k in v))),
                  'non-monotonic motion counter')
            ticks.append(v)
        elif 'P1quality:' in line:
            v=fields(line,'P1quality','type unavailable low medium high missing factory published batched')
            i=v['type']
            check(1<=i<=5 and NAMES[i] in sensors and NAMES[i] not in quality,'invalid motion status type')
            k=NAMES[i];stream=sensors[k]
            good=v['low']+v['medium']+v['high']
            check(good+v['unavailable']+v['missing']==stream['samples'] and v['published']<=good and
                  v['published']+v['batched']<=stream['samples'] and
                  v['published']>=(ticks[-1][('','accel','gyro','mag','light','prox')[i]] if ticks else 0),
                  'motion quality counters')
            quality[k]=v
        elif 'P1cal:' in line:
            v=fields(line,'P1cal','type events quality flags applied')
            i=v['type']
            check(i in (7,8) and NAMES[i] in sensors and NAMES[i] not in cal and
                  v['quality']<=3 and v['flags']<=7 and v['applied']<=v['events'] and
                  (v['events'] or not (v['quality'] or v['flags'])),'calibration totals')
            cal[NAMES[i]]=v
        elif 'P1sdeny:' in line:
            check(refusals is None,'duplicate denial counters')
            refusals=fields(line,'P1sdeny','nonread outside calibration config info control platform open dir stat')
            check(refusals['nonread']==sum(refusals[k] for k in ('outside','calibration','config','info','control','platform')) and
                  refusals['nonread']+sum(refusals[k] for k in ('open','dir','stat'))==fs['access']['denied'],
                  'file refusal accounting')
    check(set(quality)==set(sensors)&set(PHYSICAL) and set(cal)==set(sensors)&{'gyro_cal','mag_cal'} and
          refusals is not None,'incomplete motion summary')
    if link['qrtr_verified']:check([v['tick'] for v in ticks]==checkpoints,'missing motion checkpoint')
    return dict(quality=quality,calibration=cal,progress=ticks,access_denials=refusals,**userspace(text,quality))

def userspace(text,quality):
    cycles={};hid={};created={};worker=[];begin=finish=0;native={}
    cm_names=('accel','gyro','mag','fusion')
    aliases={'P1cm: cycle':'cycle accel gyro mag fusion heading frames',
        'P1cm: start':'start accel gyro mag fusion','P1cm: result':'result type samples changes invalid backwards',
        'P1cm: source':'source accel gyro mag light prox','P1cm: wait':'wait error',
        'P1cm: unavailable':'unavailable','P1hid: worker':'worker','P1hid: make':'make ok',
        'P1hid: done':'done failures mask','P1hid: wait':'wait error'}
    for line in text.splitlines():
        if 'P1hid:' not in line and 'P1cm:' not in line:continue
        if line=='P1cm: begin=1':begin+=1;continue
        if line=='P1cm: end=2':finish+=1;continue
        if line.startswith('P1hid: tick='):
            names='tick type service opened us sets copies seen sent nonzero corrected over stale errors'.split()
            m=re.fullmatch('P1hid: '+' '.join(k+(r'=(-?\d+)' if k=='us' else r'=(\d+)') for k in names),line)
            check(m,'broken motion HID trace')
            v=dict(zip(names,map(int,m.groups()),strict=True))
            i=v['type']
            check(1<=i<=3 and v['opened']<=v['service']<=1 and v['nonzero']<=v['sent']<=v['seen'] and
                  v['corrected']<=v['sent'] and (not v['sent'] or (v['service'] and NAMES[i] in quality)) and
                  v['seen']<=quality.get(NAMES[i],{}).get('published',0),'invalid HID report')
            key=NAMES[i];old=hid.get(key)
            if old:check(all(v[k]>=old[k] for k in ('tick','sets','seen','sent','nonzero','corrected','copies','over','stale','errors')),
                         'motion HID totals went backwards')
            hid[key]=v;continue
        key=line.partition('=')[0]
        check(key in aliases,'unknown motion consumer message')
        v=fields(line,line.split(':')[0],aliases[key])
        if 'worker' in v:worker.append(v['worker'])
        elif 'make' in v:
            i=v['make']
            check(1<=i<=3 and NAMES[i] not in created and v['ok']<=1,'duplicate HID registration')
            created[NAMES[i]]=bool(v['ok'])
        elif 'cycle' in v or 'start' in v or 'result' in v or 'source' in v:
            tag=key.split()[-1];c=v[tag]
            check(c in (1,2),'unexpected CoreMotion cycle')
            row=cycles.setdefault(c,{})
            if tag=='result':
                i=v['type'];check(1<=i<=4 and v['changes']<=max(0,v['samples']-1) and 'start' in row,'bad CoreMotion counts')
                tag=cm_names[i-1]
            if tag in ('start','cycle'):check(all(v[k]<=1 for k in cm_names),'invalid CoreMotion flag')
            check(tag not in row,'duplicate CoreMotion report')
            row[tag]=v
    check(begin<=1 and finish<=begin and len(worker)<=1,'unexpected consumer restart')
    for k in cm_names:
        native[k]=bool(finish and all(k in cycles.get(i,{}) and
            cycles[i][k]['samples']>1 and cycles[i][k]['changes'] and
            not (cycles[i][k]['invalid'] or cycles[i][k]['backwards']) for i in (1,2)))
    starts=len(re.findall(r'Successfully spawned locationd\[\d+\]',text))
    return dict(locationd_spawns=starts,hid_created=created,hid_last=hid,control_probe_started=bool(begin),
        control_probe_finished=bool(finish),coremotion=cycles,changing_native_streams=[k for k in cm_names if native[k]])
