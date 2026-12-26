"""Collect only aggregate, non-positional evidence of compass delivery in RAM."""
import re
from sensor_rpc_device import fields
from ssc_device import NAMES
from snapshot import check

def parse(text,link):
    motion=link['motion'];quality=motion['quality']
    first={};checkpoints={};launch=None;light=None;ready=None;delivery=[];used=[]
    sessions=[];pid=None;exited=set();seen=set()
    def finish():
        check(len(delivery)==len(used),'missing application read totals')
        return dict(adapter=ready,statistics=len(delivery),last_delivery=delivery[-1] if delivery else {},
                    last_reads=used[-1] if used else {})
    for line in text.splitlines():
        spawn=re.search(r'Successfully spawned Compass\[(\d+)\]',line)
        if spawn:
            next_pid=int(spawn[1])
            check(next_pid not in seen and (pid is None or pid in exited),'overlapping Compass processes')
            if pid is not None:
                check(ready is not None,'missing Compass instance')
                sessions.append(finish())
                ready=None;delivery=[];used=[]
            pid=next_pid;seen.add(pid)
        end=re.search(r'UIKitApplication:com\.apple\.compass\[.{0,80}?\[(\d+)\]\).*exited due to exit\(0\)',line)
        if end and int(end[1])==pid:exited.add(pid)
        if 'P1initial:' in line:
            v=fields(line,'P1initial','type before after')
            i=v['type']
            check(1<=i<=5 and NAMES[i] in quality and NAMES[i] not in first and
                  v['before']+v['after']==quality[NAMES[i]]['unavailable'],'invalid startup reliability')
            first[NAMES[i]]=v
        elif 'P1bearing:' in line:
            v=fields(line,'P1bearing','cycle used available vertical matched missing tilt_avg tilt_max delta_avg delta_max')
            c=v['cycle']
            check(c in (1,2) and c not in checkpoints and v['matched']<=v['available'] and
                  v['available']+v['vertical']==v['used'] and v['used']+v['missing']<=120 and
                  all(v[p+'_avg']<=v[p+'_max']<=18000 and (v['matched'] or not v[p+'_max'])
                      for p in ('tilt','delta')),'invalid bearing comparison')
            checkpoints[c]=v
        elif 'P1lux:' in line:
            check(light is None,'duplicate ALS status')
            light=fields(line,'P1lux','service opened sets copies seen sent nonzero errors')
            check(light['opened']<=light['service']<=1 and light['nonzero']<=light['sent']<=light['seen']
                <=quality.get('ambient_light',{}).get('published',0) and
                (light['service'] or not light['sent']),'invalid ALS status')
        elif 'P1launch:' in line:
            check(launch is None,'repeated launch request')
            launch=fields(line,'P1launch','workspace signature requested')
            check(launch['requested']<=launch['signature']<=launch['workspace']<=1,'bad Compass launch')
        elif 'P1bridge:' in line:
            if line.startswith('P1bridge: ready='):
                check(ready is None,'repeated Compass initialisation')
                ready=fields(line,'P1bridge','ready uid')
                check(ready['ready']<=1 and ready['uid']==501,'invalid adapter initialisation')
            elif line.startswith('P1bridge: tick='):
                v=fields(line,'P1bridge','tick start stop frames pulls native disabled io last gap served distinct magnetic')
                check(ready and ready['ready'] and len(delivery)==len(used) and
                      (v['tick'] in (1,*range(5,101,5)) or ('service' in link and v['tick'] in range(120,601,20))) and max(v['distinct'],v['magnetic'])<=v['served'] and
                      v['frames']<=15 and (not v['served'] or (v['start'] and v['frames']&4)) and
                      sum(v[k] for k in ('native','disabled','io','gap','served'))<=v['pulls'] and
                      (not delivery or (delivery[-1]['tick']<v['tick'] and all(v[k]>=delivery[-1][k]
                        for k in v if k!='last'))),'invalid Compass sample count')
                delivery.append(v)
            else:
                v=fields(line,'P1bridge','consumed heading gravity field')
                check(len(used)<len(delivery) and delivery[len(used)]['tick']==v['consumed'] and
                    (not used or all(v[k]>=used[-1][k] for k in v)),'unmatched Compass read counts')
                used.append(v)
    check(set(first)==set(quality) and (not motion['control_probe_finished'] or set(checkpoints)=={1,2}),
          'missing sensor summary')
    check('P1hid: done=' not in text or light is not None,'missing light sensor summary')
    launches=len(re.findall(r'Successfully spawned Compass\[\d+\]',text))
    faults=len(re.findall(r'(?:\bCompass\[\d+\]|UIKitApplication:com\.apple\.compass\[.{0,80}?\[\d+\]\))'
                          r'.{0,100}(?:SIGSEGV|SIGBUS|SIGABRT|EXC_BAD_ACCESS)',text))
    check(len(delivery)==len(used),'missing application read totals')
    check(not delivery or (launches and launch and launch['requested']),'unmatched application activity')
    backboard=len(re.findall(r'Successfully spawned backboardd\[\d+\]',text))
    if 'P1hid: worker=' in text:
        check(backboard==1 and not re.search(r'com\.apple\.backboardd \[\d+\]\).*exited due to SIG(?:SEGV|BUS|ABRT)',text),
              'unstable BackBoard')
    last=delivery[-1] if delivery else {}
    reads=used[-1] if used else {}
    if sessions:sessions.append(finish())
    return dict(**({'instances':sessions} if sessions else {}),quality_zero=first,comparisons_centidegrees=checkpoints,light=light,request=launch,
        launchd_spawns=launches,backboardd_spawns=backboard,known_fault_records=faults,adapter=ready,statistics=len(delivery),
        last_delivery=last,last_reads=reads,magnetic_data_read=bool(reads.get('heading') and last.get('magnetic')),
        display_checked_in_sensor_log=False,geographic_position_requested_by_probe=False,
        absolute_bearing_verified=False)
