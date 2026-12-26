"""Summarize SSC acknowledgements, sensor enumeration and actual streams separately."""
import re
from snapshot import check
NAMES=('registry','accel','gyro','mag','ambient_light','proximity','sensor_temperature','gyro_cal','mag_cal','geomag_rv','game_rv','device_orient')
def parse(text,link,motion=False,fusion=False):
    check(not fusion or motion,"missing motion mode")
    lookup=dict(enumerate([0,1,2,3,4,5,6]+([10,11] if motion else [])))
    feeds={1:7,2:8,3:9}
    if motion:feeds.update({4:12,5:13,7:14,8:15})
    if fusion:
        lookup.update({9:16,10:17,11:18})
        feeds.update({9:19,10:20,11:21})
    types={v:k for d in (lookup,feeds) for k,v in d.items()}
    query={};streams={};slots={};summary=None;limits={}
    formats={'P1ssc: slot':'slot type sent reply client result error packets bad foreign late other close',
        'P1suid: type':'type reports named last_named count','P1ssc: peer':'peer port lost unexpected opened closed',
        'P1ssc: stream':'stream configs samples changes first last disable reply result error'}
    for line in text.splitlines():
        if 'P1ssc:' not in line and 'P1suid:' not in line:continue
        m=re.fullmatch(r'P1ssc: range=(\d+) min=(-?\d+)/(-?\d+)/(-?\d+) max=(-?\d+)/(-?\d+)/(-?\d+)',line)
        if m:
            a,*v=map(int,m.groups())
            check(a in feeds and a not in (7,8) and a in streams and a not in limits and
                  all(-2147483647<=x<=y<=2147483647 for x,y in zip(v[:3],v[3:])),'bad SSC limits')
            limits[a]=dict(minimum=v[:3],maximum=v[3:]);continue
        key=line.partition('=')[0]
        check(key in formats and not summary,'unexpected SSC record or order')
        keys=formats[key].split()
        m=re.fullmatch(line.split()[0]+' '+' '.join(k+r'=(\d+)' for k in keys),line)
        check(m,'incomplete SSC record')
        v=dict(zip(keys,map(int,m.groups()),strict=True))
        if 'slot' in v:
            i=v['slot']
            check(i in types and i not in slots and v['type']==types[i] and
                  v['client']<=v['reply']<=v['sent']<=1 and v['close']<=1,'bad SSC slot')
            slots[i]=v
        elif 'reports' in v:
            i=v['type']
            check(i in lookup and lookup[i] in slots and i not in query and v['last_named']<=1 and
                  v['last_named']<=v['named']<=v['reports'] and v['count']<=32 and
                  (v['reports'] or not v['count']) and (slots[lookup[i]]['packets'] or not v['reports']),'bad SUID report')
            query[i]=v
        elif 'stream' in v:
            i=v['stream'];n=v['samples']
            check(i in feeds and feeds[i] in slots and i not in streams and i in query and
                v['reply']<=v['disable']<=1 and v['changes']<=max(0,n-1) and
                ((not n and v['first']==v['last']==0) or (n==1 and v['first']==v['last']>0) or
                 (n>1 and 0<v['first']<v['last'])),'bad SSC stream')
            streams[i]=v
        else:summary=v
    check(summary and summary['lost']<=1 and summary['opened']==len(slots)==len(query)+len(streams) and
          summary['closed']==sum(r['close'] for r in slots.values()) and
          set(limits)=={i for i,r in streams.items() if r['samples']},'incomplete sensor records')
    session=link['session']
    if not summary['lost'] and summary['opened']:
        check(summary['peer']==link['polls']['peer']==session['ssc_node'] and summary['port']==session['ssc_port'] and
              summary['port']>0,'unmatched SSC peer')
    check(sum(r['reply']+r['packets'] for r in slots.values())+sum(t['reply'] for t in streams.values())<=session['in']
          and sum(r['sent']+r['close'] for r in slots.values())+sum(t['disable'] for t in streams.values())<=session['out'],
          'more SSC messages than QRTR packets')
    def ack(i):
        p=slots[i]
        return bool(p['reply'] and p['client'] and not (p['result'] or p['error'] or p['bad'] or p['foreign']))
    valid=link['clean_link'] and not (summary['lost'] or summary['unexpected']) and summary['opened']==summary['closed']
    reports=[i for i,k in query.items() if k['reports'] and ack(lookup[i])]
    resolved=[i for i in reports if query[i]['last_named'] and query[i]['count']==1]
    check(set(streams)<=set(resolved),'stream without matching unique query result')
    samples=[]
    for i,r in streams.items():
        if r['samples']:r.update(limits[i])
        if valid and ack(feeds[i]) and r['reply'] and not (r['result'] or r['error']) and r['samples']>1 and r['changes']:
            samples.append(NAMES[i])
    return dict(ssc=dict(endpoint=summary,clean=bool(valid),control_acks=sum(ack(lookup[i]) for i in query),
        queries={NAMES[i]:dict(**row,port=slots[lookup[i]]) for i,row in query.items()},
        streams={NAMES[i]:dict(**row,port=slots[feeds[i]]) for i,row in streams.items()},
        answered=[NAMES[i] for i in reports],resolved=[NAMES[i] for i in resolved],
        changing_streams=samples),physical_sampling=any(k in samples for k in NAMES[1:6]))
