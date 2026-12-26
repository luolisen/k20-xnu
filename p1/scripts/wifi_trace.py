"""Read-only interpretation of the station cache, HTT counters and failed request windows."""
import argparse,os,re
from snapshot import ROOT,PRIVATE,check
from pack_ram import unpack_xnup
from store_recovery import write_json
import wifi_bands as bands, wifi_air as air, field_link as link
CACHE=re.compile(r'^P1suite: matches=1 mhz=(\d+) group=(\d+) pair=(\d+)/(\d+) akm=(\d+)/(\d+) caps=(\d+)$',re.M)
UNKNOWN=re.compile(r'^P1suite: matches=(\d+) unavailable=1$',re.M)
HTT=re.compile(r'^P1htt: ok=(\d+) discard=(\d+) noack=(\d+) postpone=(\d+) unknown=(\d+) pending=(\d+) peak=(\d+) limit=(\d+) invalid=(\d+)$',re.M)
FIELDS='ok discard noack postpone unknown pending peak limit invalid'.split()
WIRE=FIELDS[:5]

POWER=re.compile(r'^P1txconf: unset=([01]) limit=(-?\d+) channel=(-?\d+) reg=(-?\d+) kept=([01])$',re.M)
MGMT=re.compile(r'^P1mg: try=([123]) tx=(\d+) ack=(\d+) unconfirmed=(\d+) freed=(\d+) rx=(\d+) match=(\d+) beacon=(\d+) answer=([0-4])$',re.M)
MGKEYS='try tx ack unconfirmed freed rx match beacon answer'.split()
REG=re.compile(r'^P1reg: rules=(\d+) band=(\d+) usable=(\d+) total=(\d+) passive=(\d+)$',re.M)
PHASE=re.compile(r'^P1resp: ignored_auth=(\d+) ignored_assoc=(\d+) answer=([0234])$',re.M)

PICK=re.compile(r'^P1pick: fixed=([01]) scans=([0-3]) found=([01]) stale=([01])$',re.M)
def selections(t):
    result=[];prev=0
    for i,item in enumerate(link.JOIN.finditer(t)):
        block=t[prev:item.start()];prev=item.end()
        matches=list(PICK.finditer(block))
        if not matches:continue
        m=matches[0];fixed,scans,found,stale=map(int,m.groups())
        targets=list(bands.TARGET.finditer(block))
        check(len(matches)==1 and len(targets)==found and not (stale and found) and
              (not found or m.end()<targets[0].start()) and (found or int(item[1])!=0) and
              (found or stale or scans==3),'invalid association target evidence')
        result.append(dict(attempt=i,requested_bssid=bool(fixed),scans=scans,found=bool(found),stale=bool(stale)))
    check(len(result)==t.count('P1pick:'),'unattributed association target')
    return result

def responses(t):
    out=[];start=0
    for i,m in enumerate(link.JOIN.finditer(t)):
        b=t[start:m.start()];start=m.end()
        rows=list(PHASE.finditer(b))
        if not rows:continue
        p=rows[0];auth,assoc,result=map(int,p.groups())
        check(len(rows)==1 and max(auth,assoc)<1<<32 and b.count('lx: ASSOCIATION:')==1 and
              0<=b.find('lx: AUTHENTICATION: the access point accepts')<p.start()<
              b.find('lx: ASSOCIATION:') and (result==2)==('lx: ASSOCIATION: THE ACCESS POINT ACCEPTS' in b)
              and (result==2 or int(m[1])!=0),'unexpected association phase')
        out.append(dict(attempt=i,ignored_auth=auth,ignored_assoc=assoc,answer=result))
    check(len(out)==t.count('P1resp:'),'unattributed response state')
    return out

def regulatory(t):
    rows=[];seen=set()
    for m in REG.finditer(t):
        rules,band,usable,total,passive=map(int,m.groups())
        check(band in (0,1) and band not in seen and 0<rules<=256 and
              0<=passive<=usable<=total<=256 and total>0,'invalid pre-registration rules')
        rows.append(dict(rules=rules,band=band,usable=usable,total=total,passive=passive))
        seen.add(band)
    check(len(rows)==t.count('P1reg:') and (not rows or seen=={0,1}),'incomplete pre-registration reports')
    return rows

def management(t):
    """Keep cumulative asynchronous completions. Never match an ACK to a specific try."""
    prev=0;rows=[];seen=0;last=None
    for attempt,end in enumerate(link.JOIN.finditer(t)):
        b=t[prev:end.start()];prev=end.end()
        cfg=list(POWER.finditer(b));ms=list(MGMT.finditer(b))
        check(len(cfg)==b.count('P1txconf:')<=1 and len(ms)==b.count('P1mg:')<=3,
              'incomplete management sequence')
        if not cfg:
            check(not ms,'missing power context')
            continue
        target=list(bands.TARGET.finditer(b));width=list(bands.WIDTH.finditer(b));p=cfg[0]
        check(len(target)==len(width)==1 and target[0].end()<width[0].start()<p.start(),
              'missing station selection')
        unset,dbm,chan,reg,kept=map(int,p.groups())
        check(all(-128<=x<128 for x in (dbm,chan,reg)) and (not unset or dbm==0),'invalid power state')
        row=dict(attempt=attempt,frequency_mhz=int(target[0][2]),width_mhz=int(width[0][1]),status=int(end[1]),
                 unset=bool(unset),explicit_limit_dbm=None if unset else dbm,
                 channel_max=chan,channel_reg_max=reg,regd_applied=bool(kept),samples=[])
        for j,m in enumerate(ms):
            v=dict(zip(MGKEYS,map(int,m.groups()),strict=True))
            check(p.end()<m.start() and v['try']==j+1 and all(n<=0xffffffff for n in v.values())
                  and (j==len(ms)-1 or v['answer']==0) and (not last or
                      all(v[k]>=last[k] for k in MGKEYS[1:-1])),'unexpected management counters')
            row['samples'].append(v);last=v;seen+=1
        if ms:
            auth=b.find('lx: AUTHENTICATION:')
            check(ms[-1].end()<auth and b.count('lx: AUTHENTICATION:')==1 and
                  (row['status'] or last['answer']==1),'missing authentication result')
        rows.append(row)
    check(len(rows)==t.count('P1txconf:') and seen==t.count('P1mg:'),'unattributed management reports')
    return rows

def audit(t):
    results=[];prev=0;active={s['attempt']:s for s in bands.suites(t)}
    for i,j in enumerate(link.JOIN.finditer(t)):
        block=t[prev:j.start()];prev=j.end()
        ms=list(CACHE.finditer(block));unknown=list(UNKNOWN.finditer(block))
        check(len(ms)+len(unknown)==block.count('P1suite:')<=1,'ambiguous RSN audit')
        if not ms:
            if unknown:results.append(dict(attempt=i,matches=int(unknown[0][1]),available=False))
            continue
        m=ms[0];freq,group,pair,pairs,akm,akms,caps=map(int,m.groups())
        targets=list(bands.TARGET.finditer(block))
        check(len(targets)==1 and targets[0].end()<m.start() and group<32 and
              0<pair<1<<32 and 0<akm<1<<32 and pair.bit_count()<=pairs and akm.bit_count()<=akms and
              4*(pairs+akms)+10<=255 and caps<65536 and i in active,'invalid selector report')
        a=active[i]
        match=(int(targets[0][2])==freq and group==a['group_suite_type'] and bool(pair & 16)==a['pairwise_ccmp']
               and bool(akm & 4)==a['offers_psk'] and bool(akm & 256)==a['offers_sae'])
        results.append(dict(attempt=i,matches=1,available=True,frequency_mhz=freq,group_type=group,
            pair_types=[j for j in range(32) if pair&(1<<j)],pair_count=pairs,
            akm_types=[j for j in range(32) if akm&(1<<j)],akm_count=akms,capabilities=caps,
            consistent_with_selection=match))
    check(len(results)==t.count('P1suite:'),'unattributed audit')
    return results

def htt(t,snaps):
    rows=[];prev=0
    if 'P1htt:' not in t:return rows
    for i,(start,end,_,_) in enumerate(snaps):
        ms=list(HTT.finditer(t,prev,start));prev=end
        check(len(ms)==1,'unpaired HTT report')
        v=dict(zip(FIELDS,map(int,ms[0].groups()),strict=True))
        check(all(0<=x<=0xffffffff for x in v.values()) and v['pending']<=v['peak']<=v['limit'] and
              (not rows or all(v[k]>=rows[-1][k] for k in WIRE+['peak','invalid'])),'invalid HTT snapshot')
        rows.append(v)
    check(t.count('P1htt:')==len(rows),'truncated HTT report')
    return rows

def windows(t):
    events=list(link.CHANGE.finditer(t));snap=air.snapshots(t);fw=htt(t,snap)
    req,done=air.requests(t)
    intervals=[]
    for number,e in enumerate(events):
        if int(e[1])!=1:continue
        stop=events[number+1].start() if number+1<len(events) else len(t)
        requests=[(pos,r) for pos,r in req if e.end()<pos<stop]
        ix=[i for i,(start,end,up,_) in enumerate(snap) if e.end()<start<end<stop and up]
        entry=dict(requests=len(requests),snapshots=len(ix),runs=[])
        if fw and ix:entry.update(htt_start=fw[ix[0]],htt_end=fw[ix[-1]],max_sampled_pending=max(fw[i]['pending'] for i in ix))
        j=0
        while j<len(requests):
            if requests[j][1]['last_observed']=='http':j+=1;continue
            k=j
            while k+1<len(requests) and requests[k+1][1]['last_observed']!='http':k+=1
            left=requests[j-1][0] if j else e.end()
            right=requests[k][0]
            inside=[i for i in ix if left<snap[i][0] and snap[i][1]<right]
            row=dict(first_failed=requests[j][1]['n'],last_failed=requests[k][1]['n'],consecutive=k-j+1,
                samples=len(inside),later_http=k+1<len(requests))
            if len(inside)>1:
                a,b=inside[0],inside[-1];d=air.delta(snap[a][3],snap[b][3])
                row['delta']={key:d[key] for key in ('submit','error','ack','unack','free','in_unicast','in_group',
                     'out_tcp443_syn','in_tcp443_synack','out_dns_udp','in_dns_udp')}
                if fw:
                    row['firmware_delta']={key:fw[b][key]-fw[a][key] for key in WIRE}
                    row['pending_start_end']=[fw[a]['pending'],fw[b]['pending']]
            entry['runs'].append(row);j=k+1
        intervals.append(entry)
    return dict(audit=audit(t),selection=selections(t),management=management(t),regulatory=regulatory(t),responses=responses(t),
                htt_samples=len(fw),intervals=intervals,probe_finished=done)

def power_policy(kernel,args,marker,t,management):
    flag=b'wifi_tx_auto=1'
    switches=[a for a in args if a.startswith(b'wifi_tx_auto=')]
    check(switches==([flag] if marker else []),'unexpected power selection')
    default=b'P1txinit: unconfigured=1' in kernel
    announcements=list(re.finditer(r'^P1txinit: unconfigured=1$',t,re.M))
    check(len(announcements)==t.count('P1txinit:') and bool(announcements)==default and
          (not default or not management or announcements[0].end()<t.index('P1txconf:')) and
          (not (marker or default) or b'P1txconf: unset=' in kernel) and
          all(v['unset']==(default or marker) for v in management),'power policy mismatch')
    return dict(firmware_power_comparison=marker,unconfigured_by_default=default,
                interface_initializations=len(announcements))

def report(n):
    b=bands.report(n)
    run=PRIVATE/'runs'/b['run'];x=unpack_xnup((run/'ios.xnup').read_bytes())
    args=x['cmdline'].rstrip(b'\0').split()
    check(all(args.count(k)==1 for k in (b'wifi=1',b'p1_join=1',b'ufs_write=0',b'modem=0',b'ipa_preboot=2')) and
        not any(k.startswith((b'p1_bus=',b'var_hfs=',b'loader_return_after=')) for k in args),'not RAM Wi-Fi trial')
    t,c=link.continuous(link.reads(PRIVATE/'observations'/str(n)/'log',run))
    check(c==b['coverage'],'USB inputs changed')
    record=windows(t)
    check(b['probe_finished']==record['probe_finished'] and len(record['intervals'])==len(b['joins']),'association history changed')
    if b'P1htt: ok=' in x['kernel']:check(record['htt_samples']==len(air.snapshots(t)),'missing HTT observation')
    record.update(power_policy(x['kernel'],args,(run/'wifi-fw-power').is_file(),t,record['management']))
    if b'P1txconf: unset=' in x['kernel']:
        check(len(record['management'])==t.count('lx: the access point is made known to the driver: 0\n'),
              'missing management diagnostics')
    if b'P1reg: rules=' in x['kernel']:
        check(record['regulatory'] and all(m['regd_applied'] and
            0<=m['channel_max']<=m['channel_reg_max'] for m in record['management']),
            'missing pre-registration rules or inconsistent limits')
    if b'P1resp: ignored_auth=' in x['kernel']:
        check(len(record['responses'])==t.count('lx: ASSOCIATION:'),'incomplete association response evidence')
    if b'P1pick: fixed=' in x['kernel']:
        check(sum(r['found'] for r in record['selection'])==len(list(bands.TARGET.finditer(t))),
              'missing association target history')
    record.update(trial=n,run=b['run'],kernel_sha256=b['kernel_sha256'],root_sha256=b['root_sha256'],
        coverage=c,force_20_mhz=b'wifi_wide=0' in args,
        limits=['A cache report is a second decoder of the same radio observations. No AP identity is retained.',
          'Only snapshots wholly inside one link between the preceding success or link-up and the final failure are compared.',
          'Pending includes HTT management work. Wire outcomes are firmware indications before per-ID validation.',
          'Power values are driver inputs, not measured radiated power. Authentication counters are cumulative snapshots.',
          'No matched packets, radio trace, loss percentage, native App Store transaction or guarantee of uptime.'])
    write_json(ROOT/f'evidence/p1/wifi-trace-{n}.json',record)
    print('trial',n,record['audit'],record['management'],record['intervals'])
    return record
if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('trial',type=int)
    report(ap.parse_args().trial)
