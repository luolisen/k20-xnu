"""Verify anonymous HTTPS readiness separately from native StoreKit results."""
import re
from snapshot import check
DOMAINS={0:None,1:'StoreKit',2:'NSURLError',3:'NSCocoaError',4:'POSIX',
         5:'AMS',6:'ASD',7:'OSStatus',8:'SS',255:'other'}

def storefronts(text,ok,calls):
    from gnss_device import records
    rows=records(text,'P1store')
    if not rows:
        check('P1store:' not in text,'corrupt StoreKit status')
        return {}
    check(text.count('P1store:')==len(rows) and ok.get(1) and len(calls)==2 and 2<=len(rows)<=4 and
          'P1catalog: storefront present=' not in text and
          text.index('P1gate: phase=1 ')<text.index('P1store: begin=')<text.index('P1product: begin=')<
          text.index('P1product: done=')<text.index('P1store: finished='),'incomplete storefront comparison')
    first,last=rows[0],rows[-1]
    check(list(first)==['begin','bundle','app','main'] and first['begin']==first['main']==1 and
          first['bundle'] in (0,1) and first['app'] in (0,1) and
          list(last)==['finished','turns','guard','route','ms'] and 0<=last['turns']<=2 and
          0<=last['finished']<=3 and last['guard'] in (0,1) and last['route'] in (0,1) and
          last['ms']>=calls[1]['ms'],'invalid storefront context')
    values={};mask=0
    for r in rows[1:-1]:
        check(list(r)==['api','present','region','identifier','exception','ms'] and
              all(r[k] in (0,1) for k in r if k!='ms') and 0<=r['ms']<=last['ms'] and
              max(r['region'],r['identifier'])<=r['present'] and
              (not r['exception'] or not (r['present'] or r['api'])) and
              not (mask & (1<<r['api'])),'invalid storefront result')
        mask|=1<<r['api']
        values[('legacy_background','swift_current')[r['api']]]=r
    check(mask==last['finished'],'missing storefront callback')
    return dict(storefront_comparison=dict(context=first,results=values,completion=last,
        both_finished=mask==3,main_queue_drained=last['turns']==2,account_data_recorded=False,
        scope='Own helper process. No Apple ID entry, app purchase, storefront change or app UI assertion.'))

def parse(text,sample,keys):
    from gnss_device import records
    gate=records(text,'P1gate')
    if not gate and not any(k in text for k in ('P1ready:','P1product:','P1bag:','P1store:')):return {}
    pattern=re.compile(sample.pattern.replace('P1catalog:', 'P1ready:').replace('([012])','([0-5])',1),re.M)
    matches=list(pattern.finditer(text))
    samples=[dict(zip(keys,map(int,m.groups()),strict=True)) for m in matches]
    indices=[(r['round'],r['site']) for r in samples]
    check(len(matches)==text.count('P1ready:') and indices==sorted(set(indices)) and
          all(site<=1 for rnd,site in indices),'invalid catalog readiness samples')
    bags=records(text,'P1bag')
    check([x.get('round') for x in bags]==[r for r,s in indices if not s] and
          all(list(x)==['round','document'] and x['document'] in (0,1) for x in bags),
          'missing structural iTunes bag evidence')
    check(1<=len(gate)<=2 and [x['phase'] for x in gate]==list(range(len(gate))) and
          all(list(x)==['phase','ready','attempt'] and x['ready'] in (0,1) for x in gate),
          'invalid catalog readiness stages')
    ok={}
    for phase,g in enumerate(gate):
        rows=[x for x in samples if x['round']//3==phase]
        success=False
        for i in range(3):
            if not rows:break
            n=i+3*phase
            a=rows.pop(0)
            check((a['round'],a['site'])==(n,0) and not success,'unexpected bag request')
            def good(x):
                return x['done'] and x['response'] and not (x['err'] or x['limit']) and x['http']==200 and x['bytes']>0
            bag=good(a) and a['header'] and next(x['document'] for x in bags if x['round']==n)
            if rows and rows[0]['round']==n:
                b=rows.pop(0)
                check(bag and b['site']==1,'item request before valid iTunes document')
                success=bool(good(b) and b['json'] and b['item'])
            if success:
                check(not rows,'extra attempt after success')
                break
        check(not rows and (not g['ready'] or success) and g['attempt']==(i+1 if g['ready'] else 0),
              'unconfirmed native request')
        ok[phase]=bool(g['ready'])
        marker=text.index('P1gate: phase=%d '%phase)
        check(all((m.start()<marker)==(s['round']//3<=phase) for m,s in zip(matches,samples)),
              'readiness order mismatch')
    check(all(r//3 in ok for r,_ in indices),'missing catalog gate')
    launch='P1catalog: open guard=1 en0=1'
    check(text.count(launch)<=1 and (launch not in text or
          (ok[0] and text.index(launch)>text.index('P1gate: phase=0 '))),'URL launched without a valid bag and Pages lookup')
    calls=records(text,'P1product')
    result=None
    if calls:
        check(ok.get(1) and text.index('P1gate: phase=1 ')<text.index('P1product:') and
              calls[0]==dict(begin=1,main=1,present=0) and len(calls)<=2,'unguarded native product load')
    if len(calls)==2:
        r=calls[1]
        check(list(r)=='done loaded main exception guard route domain code underlying cause ms'.split() and
              all(r[k] in (0,1) for k in ('done','loaded','main','exception','guard','route')) and
              r['done']==r['main'] and r['loaded']<=r['done'] and r['ms']>=0 and
              r['domain'] in DOMAINS and r['underlying'] in DOMAINS and
              (r['domain'] or not (r['code'] or r['underlying'])) and (r['underlying'] or not r['cause'])
              and not (r['loaded'] and r['domain']),'invalid native product result')
        result=dict(**r,error_family=DOMAINS[r['domain']],underlying_family=DOMAINS[r['underlying']])
    return dict(**storefronts(text,ok,calls),product=dict(gates=gate,requests=samples,documents=bags,
        url_requested=launch in text,api_called=bool(calls),completion=result,
        information_loaded=bool(result and result['loaded'] and not result['exception']),
        controller_presented=False,rendering_verified=False,sign_in_attempted=False,install_attempted=False))
