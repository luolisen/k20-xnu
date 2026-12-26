"""Cross-check controller, firmware quaternions and independent iOS callbacks.
Only aggregate data are exported. A reported capability is never a sample.
"""
import re
from snapshot import check
from sensor_rpc_device import fields
from ssc_device import NAMES

ROT=NAMES[9:11]
def parse(text,link):
    streams=link['ssc']['streams'];motion=link['motion']
    widths={};limits={};rot={};field=None;heading={};att={};fw={}
    for line in text.splitlines():
        if 'P1decode:' in line:
            v=fields(line,'P1decode','type envelope format stamp payload min max rate dri present trusted')
            i=v['type']
            check(0<i<len(NAMES) and NAMES[i] in streams and NAMES[i] not in widths,'unexpected sensor format')
            k=NAMES[i];s=streams[k];n=s['samples']
            check(sum(v[x] for x in ('envelope','format','stamp','payload'))==s['port']['bad'] and
                  v['trusted']<=n and 0<=v['present']<=3 and v['dri']<=1 and
                  (v['present']&1 or not v['rate']) and (v['present']&2 or not v['dri']) and
                  (s['configs'] or not v['present']),'inconsistent sensor message totals')
            a,b=v['min'],v['max']
            if not n:check(a==b==0,'nonempty field count')
            elif i==4:check(1<=a<=b<=16,'bad ALS lane count')
            else:check(a==b=={1:3,2:3,3:3,5:2,9:4,10:4,11:1}.get(i),'bad sensor lane count')
            if i<=5:
                q=motion['quality'][k]
                check(v['trusted']==q['low']+q['medium']+q['high'],'sample status mismatch')
            elif i not in (9,10):check(v['trusted']==0,'unexpected sample quality')
            widths[k]=v
        elif 'P1trusted:' in line:
            m=re.fullmatch(r'P1trusted: type=(\d+) min=(-?\d+)/(-?\d+)/(-?\d+) max=(-?\d+)/(-?\d+)/(-?\d+)',line)
            check(m,'truncated trusted range')
            i,*values=map(int,m.groups())
            check(0<i<len(NAMES) and NAMES[i] in widths and NAMES[i] not in limits and
                  widths[NAMES[i]]['trusted'],'unexpected trusted sensor')
            k=NAMES[i];s=streams[k]
            check(all(a<=b<=c<=d for a,b,c,d in zip(s['minimum'],values[:3],values[3:],s['maximum'],strict=True)),
                  'trusted range exceeds all samples')
            limits[k]=dict(minimum=values[:3],maximum=values[3:])
        elif 'P1rot:' in line:
            v=fields(line,'P1rot','type unreliable low medium high published')
            i=v['type']
            check(i in (9,10) and NAMES[i] in widths and NAMES[i] not in rot,'unexpected rotation counters')
            k=NAMES[i];good=v['low']+v['medium']+v['high']
            check(v['published']<=good==widths[k]['trusted'] and good+v['unreliable']==streams[k]['samples'],
                  'rotation count mismatch')
            rot[k]=v
        elif 'P1field:' in line:
            check(field is None,'repeated calibration statistics')
            field=fields(line,'P1field','pairs raw_min raw_max adjusted_min adjusted_max gyro_prior mag_prior gyro_missed mag_missed')
            for k in ('gyro','mag'):
                h=motion['hid_last'][k]
                check(field[k+'_prior']<=h['corrected']<=h['sent']-field[k+'_missed'],'calibration use exceeds delivery')
            check(field['pairs']==motion['hid_last']['mag']['corrected'] and
                  all(field[p+'_min']<=field[p+'_max']<=56754000 and (field['pairs'] or not field[p+'_max'])
                      for p in ('raw','adjusted')),'bad magnetic aggregate')
        elif 'P1heading:' in line:
            v=fields(line,'P1heading','cycle requested events samples changes rejected invalid backwards errors last')
            c=v['cycle'];n=v['samples']
            check(c in (1,2) and c not in heading and v['requested']<=1 and (v['requested'] or not v['events']) and
                  v['changes']<=max(0,n-1) and n+v['invalid']+v['rejected']+v['backwards']<=v['events'] and
                  (v['errors'] or not v['last']),'invalid CLHeading counters')
            heading[c]=v
        elif 'P1att:' in line:
            if line.startswith('P1att: firmware='):
                v=fields(line,'P1att','firmware type samples changes rejected lost projected')
                c=v['firmware'];i=v['type'];n=v['samples']
                check(c in (1,2) and i in (9,10) and NAMES[i] not in fw.setdefault(c,{}) and
                      v['changes']<=max(0,n-1) and v['projected']<=(n if i==9 else 0),'bad firmware observation')
                fw[c][NAMES[i]]=v
            else:
                v=fields(line,'P1att','cycle frame supported active events heading calibrated errors last')
                c=v['cycle']
                check(c in (1,2) and c not in att and v['frame']==(1 if c==1 else 4) and
                      v['active']<=v['supported']<=1 and (v['supported'] or not v['events']) and
                      max(v['heading'],v['calibrated'])<=v['events'] and (v['errors'] or not v['last']),
                      'bad native attitude observation')
                att[c]=v
    check(set(widths)==set(streams) and set(limits)=={k for k,v in widths.items() if v['trusted']} and
          set(rot)==set(streams)&set(ROT),'incomplete fusion stream summary')
    if motion['control_probe_finished']:
        check(set(heading)==set(fw)==set(att)=={1,2},'native fusion observation missing')
        for c in (1,2):
            r=motion['coremotion'][c]['fusion']
            check(set(fw[c])==set(ROT) and r['samples']+r['invalid']+r['backwards']<=att[c]['events'] and
                  (motion['coremotion'][c]['cycle']['frames']&att[c]['frame']!=0)==bool(att[c]['supported']),
                  'inconsistent native and firmware observations')
    for k in ROT:
        check(sum(sum(v[k][j] for j in ('samples','rejected','lost')) for v in fw.values() if k in v)
              <=rot.get(k,{}).get('published',0),'more rotations observed than delivered')
    check('P1hid: done=' not in text or field is not None,'missing calibration pairing report')
    return dict(decode=widths,trusted_ranges=limits,firmware_rotation=rot,firmware_observed=fw,
        calibration_pairing=field,clheading=heading,device_motion=att,
        valid_heading_callbacks=sum(v['samples'] for v in heading.values()),
        native_motion_callbacks=sum(v['events'] for v in att.values()),
        orientation_verified=False,absolute_accuracy_verified=False)
