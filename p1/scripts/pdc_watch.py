"""Validate bounded, read-only PDC resampling. No IDs or RF state changes."""
import re

def evidence(text,initial):
    def rows(prefix,names):
        fields=names.split()
        pat='p1pdwatch: '+prefix+' '.join(k+r'=(-?\d+)' for k in fields)+r'(?=\s|$)'
        return [dict(zip(fields,v)) for v in sorted({tuple(map(int,v)) for v in re.findall(pat,text)})]
    anchor=rows('anchor ','slot mode')
    begin=rows('begin ','round ms mode uim slot')
    tx=rows('','round step ms seq msg kind sub rsp err ind code active pending aa pp pa ap count listed waiting')
    done=rows('complete ','round pairs ms')
    aborted=rows('abort ','reason round step')
    end=rows('end ','rounds pairs aborted pending')
    current={(v['round'],v['step']):v for v in tx}
    first={v['step']:v for v in initial['transactions'] if v['pass']==2}
    def complete():
        if not (initial['query_pairs_complete'] and anchor==[dict(slot=2,mode=1)] and not aborted and
                'p1pdwatch: abort' not in text and end==[dict(rounds=3,pairs=18,aborted=0,pending=0)] and
                len(begin)==len(done)==3 and len(tx)==len(current)==18):return False
        previous=first
        seq=len(initial['transactions'])
        for j,target in enumerate((15000,45000,90000),1):
            a,b=begin[j-1],done[j-1]
            if not (a['round']==b['round']==j and b['pairs']==j*6 and a['mode']==1 and a['uim']==4 and
                    a['slot']==2 and target<=a['ms']<=target+3500):return False
            observed={}
            last=a['ms']
            for i in range(6):
                r=current.get((j,i));seq+=1
                if not r or not (r['seq']==seq and r['msg']==(34 if i<4 else 36) and
                        r['kind']==int(i not in (0,4)) and r['sub']=={2:0,3:1}.get(i,-1) and
                        r['rsp']==r['ind']==1 and r['err']==0 and last<=r['ms']<=last+3000 and
                        all(r[k] in (0,1) for k in ('active','pending','aa','pp','pa','ap'))):return False
                last=r['ms']
                if i<4:
                    if not (r['code'] in (0,16) and r['count']==-1 and r['listed']==r['waiting']==0 and
                            (not r['code'] or not (r['active'] or r['pending']))):return False
                    for field,prior,new in [('aa','active','active'),('pp','pending','pending'),
                                            ('pa','pending','active'),('ap','active','pending')]:
                        if r[field] and not (previous[i][prior] and r[new]):return False
                    observed[i]=r
                else:
                    if not (not r['code'] and 0<=r['count']<=255 and
                            not any(r[f] for f in ('active','pending','aa','pp','pa','ap'))):return False
                    for field,key in [('listed','active'),('waiting','pending')]:
                        bits=sum((1<<idx) for idx in (range(1,4) if i==5 else [0]) if observed[idx][key])
                        if r[field]&~bits or (r[field] and not r['count']):return False
            if last!=b['ms']:return False
            previous=observed
        return True
    passed=complete()
    return dict(anchor=anchor,starts=begin,transactions=tx,completed=done,aborted=aborted,end=end,
                pairs_verified=passed,ids_exported=False,
                stable_platform_unprovisioned=passed and all(current[j,0]['code']==16 and
                  current[j,4]['count']==0 for j in (1,2,3)),
                sub1_pending_listed=passed and all(current[j,3]['pending'] and current[j,5]['waiting']&8
                  for j in (1,2,3)),
                sub1_promotions=[j for j in (1,2,3) if current[j,3]['pa']] if passed else [],
                sub1_active=[j for j in (1,2,3) if current[j,3]['active']] if passed else [])
