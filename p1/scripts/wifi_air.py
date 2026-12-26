"""Verify and compare the 096 radio counters within each association.

The worker samples counters sequentially. A row describes an interval, not
an atomic packet trace. Never join rows across disconnection or missing USB
coverage. All output fields are parsed numbers or fixed labels.
"""
import argparse,hashlib,json,re
from snapshot import ROOT,PRIVATE,check
from store_recovery import write_json
import field_link as f

AIR=re.compile(r'^P1air: submit=(\d+) error=(\d+) ack=(\d+) unack=(\d+) untracked=(\d+) free=(\d+)$',re.M)
EXTRA=re.compile(r'^P1net: rx=([01]) unicast=(\d+) group=(\d+) dns4=(\d+) dns6=(\d+) tcp4=(\d+) tcp6=(\d+) ns=(\d+) na=(\d+)$',re.M)
PATH=re.compile(r'^P1path: n=(\d+) site=(\d+) done=([01]) err=(-?\d+) http=(\d+) metric=([01]) dns=([01])/([01]) connect=([01])/([01]) tls=([01])/([01]) response=([01]) family=([046]) ms=(\d+)$',re.M)
FINISH=re.compile(r'^P1path: done n=(\d+)$',re.M)
START='P1path: waiting en0 cap=24'
SITES=['bing','apps_web','bilibili']
PK='n site done err http metric dns_start dns_end connect_start connect_end tls_start tls_end response family ms'.split()
AK='submit error ack unack untracked free'.split()
EK='unicast group dns4 dns6 tcp4 tcp6 ns na'.split()
KK=AK+[d+'_'+k for d in ['out','in'] for k in EK+f.IP_K]+['sent','received','drop_out','drop_in']

def separate_path_swaps(t):
    """Recover only a complete display submit inside the literal 'response'.

    Keep byte offsets of other events. Require the matching display completion
    and reject duplicates, truncation or any change in the interrupted field.
    """
    seen={}
    if 'rtl: s ' not in t:return t,seen
    split=re.compile(r'^(P1path: n=\d+ [^\n]{1,130} r)(tl: s (\d+) at (\d+)\n)(esponse=[^\n]{1,48}\n)',re.M)
    def recover(m):
        line=m[1]+m[5]
        frame=int(m[3]);us=int(m[4])
        v=re.findall(r'^tl: v '+str(frame)+r' ready (\d+) shown (\d+) done (\d+)$',t[m.end():m.end()+4096],re.M)
        check(PATH.fullmatch(line[:-1]) and frame and len(v)==1 and
              t.count('tl: s '+str(frame)+' at ')==1,'ambiguous path/display record')
        ready,shown,done=map(int,v[0])
        check(us<=ready<=shown<=done and done-us<1000000,'inconsistent submit timestamp')
        seen[m.start()]=frame
        return line+m[2]
    out=split.sub(recover,t)
    check(len(t)==len(out),'path log offset change')
    return out,seen

def requests(t):
    t,swaps=separate_path_swaps(t)
    rows=list(PATH.finditer(t));done=list(FINISH.finditer(t))
    check(t.count(START)==1 and re.search('^'+START+'$',t,re.M) and len(done)<=1 and
          len(rows)+len(done)+1==t.count('P1path:') and len(rows)<=24,'incomplete network probe records')
    start=t.index(START)+len(START)
    check(not done or (int(done[0][1])==len(rows) and done[0].start()>start),'wrong request count')
    out=[]
    for i,m in enumerate(rows):
        v=dict(zip(PK,map(int,m.groups())))
        check(start<m.start() and (not done or m.end()<done[0].start()) and v['n']==i and v['site']==i%3
            and (not v['http'] or 100<=v['http']<=599),'bad probe sequence or response')
        check(v['metric'] or not any(v[k] for k in PK[6:14]),'network dates without metrics')
        v['site']=SITES[v['site']]
        if m.start() in swaps:v['interleaved_display_submit']=swaps[m.start()]
        if not v['done']:stage='observer_timeout'
        elif v['http'] and not v['err']:stage='http'
        elif v['response']:stage='response_started'
        elif v['tls_end']:stage='tls_finished'
        elif v['tls_start']:stage='tls_started'
        elif v['connect_end']:stage='connected'
        elif v['connect_start']:stage='connecting'
        elif v['dns_end']:stage='resolved'
        elif v['dns_start']:stage='resolving'
        else:stage='no_stage'
        out.append((m.start(),dict(**v,last_observed=stage)))
    return out,bool(done)

def snapshots(t):
    rules=[AIR,EXTRA,EXTRA,f.IP,f.IP,f.NET]
    lines=list(re.finditer(r'^P1(?:air|net|ip):[^\n]*$',t,re.M))
    check(len(lines)%6==0 and len(lines)==sum(t.count(k) for k in ('P1air:','P1net:','P1ip:')),
          'partial or interleaved wireless snapshot')
    rows=[]
    for i in range(0,len(lines),6):
        a=[]
        for rule,line in zip(rules,lines[i:i+6]):
            m=rule.fullmatch(line[0])
            check(m,'invalid air or network record')
            a.append(list(map(int,m.groups())))
        check([v[0] for v in a[1:5]]==[0,1,0,1],'direction change inside snapshot')
        flat=a[0]+a[1][1:]+a[3][1:]+a[2][1:]+a[4][1:]+a[5][1:]
        check(all(x<=0xffffffff for x in flat[:-4]) and all(x<=0xffffffffffffffff for x in flat[-4:]),
              'out of range counter')
        v=dict(zip(KK,flat,strict=True))
        check(not rows or all(rows[-1][3][k]<=v[k] for k in v),'counter reset or overlap')
        rows.append((lines[i].start(),lines[i+5].end(),a[-1][0],v))
    return rows

def delta(first,last):
    return {k:last[k]-first[k] for k in KK}

def suffix(rows,keys):
    last=rows[-1][3]
    idx=next(i for i,row in enumerate(rows) if all(row[3][k]==last[k] for k in keys))
    return dict(start_sample=idx,following_intervals=len(rows)-1-idx,
                changes=delta(rows[idx][3],last))

def analyse(t,probe=True):
    rows=snapshots(t)
    if probe:queries,finished=requests(t)
    else:
        check('P1path:' not in t,'unexpected path probe')
        queries,finished=[],False
    changes=list(f.CHANGE.finditer(t))
    check(len(changes)==t.count('P1wifi: link'),'missing link transition')
    intervals=[]
    used=0
    for i,ev in enumerate(changes):
        if int(ev[1])!=1:continue
        next_ev=changes[i+1] if i+1<len(changes) else None
        begin=ev.end();end=next_ev.start() if next_ev else len(t)
        inside=[r for r in rows if r[0]>begin and r[1]<end and r[2]]
        used+=len(inside)
        block=t[begin:end]
        window=dict(up_number=len(intervals)+1,initial_dbm=int(ev[2]),end_status=int(next_ev[1]) if next_ev else None,
            snapshots=len(inside),firmware_down=block.count('native ath10k firmware DOWN'),
            scan_completions=block.count('K20/P1 WLAN scan status='),
            request_results_logged=[v['n'] for p,v in queries if begin<p<end])
        if inside:
            window.update(first=inside[0][3],last=inside[-1][3],changes=delta(inside[0][3],inside[-1][3]))
            window['since_last_increase']={}
            for name,keys in [('ack',['ack']),('completion',['ack','unack','untracked','free']),
                ('unicast',['in_unicast']),('dns_and_synack',['in_dns_udp','in_tcp443_synack']),
                ('ipv6_advert',['in_na'])]:
                item=suffix(inside,keys)
                item['later_scans']=t.count('K20/P1 WLAN scan status=',inside[item['start_sample']][1],inside[-1][1])
                window['since_last_increase'][name]=item
        intervals.append(window)
    return dict(snapshots=len(rows),outside_or_crossing_link=len(rows)-used,associations=intervals,
        probe_present=probe,probe_finished=finished,requests=[q for _,q in queries],
        http_responses=sum(q['last_observed']=='http' for _,q in queries),
        limits=['Cumulative, asynchronous counts. Differences exclude the first sample in each link.',
        'Submit reports driver entry. Completion includes encapsulated control traffic. Unack includes discard.',
        'No packet matching. A request can start before the association where the result is logged.',
        'HTTP responses include redirects and errors. The Apple website does not validate native store services.'])

def report(n):
    import stream_device
    link=f.report(n)
    run=PRIVATE/'runs'/link['run']
    doc=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    checked=stream_device.inputs(n,run,doc)
    files=f.reads(PRIVATE/'observations'/str(n)/'log',run)
    t,c=f.continuous(files)
    check(c==link['coverage'] and b'P1air: submit=' in (f.P/f'out/validated/ios-{n}/kernel.macho').read_bytes(),
          'different capture or missing driver counters')
    result=analyse(t,'bin/net-check' in checked['components'])
    check(len(result['associations'])==len(link['associations']) and
          result['snapshots']==link['network_snapshots'],'unequal sample set')
    result.update(trial=n,run=run.name,coverage=c,kernel_sha256=doc['kernel_sha256'],
        root_sha256=doc['root_sha256'],components=checked['components'])
    write_json(ROOT/f'evidence/p1/wifi-air-{n}.json',result)
    return result

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('trial',type=int)
    result=report(ap.parse_args().trial)
    print('snapshots',result['snapshots'],'links',len(result['associations']),
          'requests',len(result['requests']),'http',result['http_responses'])
