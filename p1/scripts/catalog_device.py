"""Count only typed events from an anonymous Store run. No identifiers or log strings."""
from pathlib import Path
import argparse,collections,hashlib,json,os,re
from snapshot import ROOT,PRIVATE,check
from pack_ram import P,unpack_xnup
from field_link import continuous,reads
from store_recovery import write_json
from catalog import SERVICES
SAMPLE=re.compile(r'^P1catalog: round=([012]) site=([0-4]) done=([01]) err=(-?\d+) http=(\d+) bytes=(\d+) limit=([01]) dns=([01]) conn=([01]) tls=([01]) response=([01]) header=([01]) plist=([01]) json=([01]) item=([01]) ms=(\d+)$',re.M)
KEYS='round site done err http bytes limit dns conn tls response header plist json item ms'.split()
def stock_lifecycle(t):
    """Pair exact launchd service events within one interval. Export no PIDs or log text."""
    from datetime import datetime
    from statistics import median
    events=re.compile(r'^com\.apple\.xpc\.launchd\|(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{6}) '
        r'\(user/501/com\.apple\.fairplayd\.H2 \[(\d+)\]\) <[^>]+>: '
        r'(?:Successfully spawned fairplayd\.H2\[(\d+)\] because ipc \(mach\)|exited due to (.+))$',re.M)
    started={};launch=[];lifetimes=[];unpaired=other=0
    for m in events.finditer(t):
        when=datetime.fromisoformat(m[1])
        if m[3]:
            check(m[2]==m[3] and m[2] not in started,'ambiguous system program launch')
            started[m[2]]=when;launch.append(when)
        else:
            start=started.pop(m[2],None)
            if start is None:unpaired+=1;continue
            if m[4]!='exit(0)':other+=1;continue
            duration=(when-start).total_seconds()
            check(duration>=0,'reversed service clock')
            lifetimes.append(round(duration*1000,3))
    spacing=[round((b-a).total_seconds(),3) for a,b in zip(launch,launch[1:]) if b>=a]
    return dict(ipc_launches=len(launch),exit_zero_paired=len(lifetimes),other_paired_exits=other,
         median_runtime_ms=median(lifetimes) if lifetimes else None,
         median_interval_s=median(spacing) if spacing else None,unpaired_exits=unpaired,pending=len(started))

def parse(t):
    import catalog_product
    rows=[dict(zip(KEYS,map(int,m.groups()))) for m in SAMPLE.finditer(t)]
    indices=[r['round']*5+r['site'] for r in rows]
    check(indices==sorted(set(indices)),'duplicate or reordered Store samples')
    bysite={str(s):[r for r in rows if r['site']==s] for s in range(5)}
    def valid(s):
        return [r for r in bysite[str(s)] if r['done'] and not r['err'] and r['response'] and not r['limit']]
    def counts(service):
        name=re.escape(service)
        return dict(spawned=len(re.findall(r'Successfully spawned '+name+r'\[\d+\]',t)),
             failed_lookups=len(re.findall(r'failed lookup: name = com\.apple\.'+name+r'(?:[.,]|\s)',t)),
             abnormal_exits=len(re.findall(r'com\.apple\.'+name+r' \[\d+\]\) [^\n]*exited due to (?!exit\(0\))',t)))
    return dict(**catalog_product.parse(t,SAMPLE,KEYS),samples=rows,original_job=stock_lifecycle(t),complete_sequence=indices==list(range(15)) and 'P1catalog: path-end' in t,
       bag_header_count=sum(s['http']==200 and s['header'] for s in valid(0)),
       pages_item_count=sum(s['http']==200 and s['json'] and s['item'] for s in valid(1)),
       account_host_head_status=[r['http'] for r in valid(3)],
       services={k:counts(k) for k in (*SERVICES,'AppStore','Preferences','fairplayd')},
       embedded_lookup_failures=t.count('failed lookup: name = com.apple.identityservicesd.embedded.auth,'),
       overlay_verified='P1ids: stock bundle mount=1 executable=1' in t,
       guarded='p1ui-owner: guarded RAM input ready' in t,trace_disabled='p1ui-owner: touch tracing off' in t,
       position_records=len(re.findall(r'^tl: p ',t,re.M)),physical_takeover='p1ui-owner: physical input' in t,
       no_route_at_open='P1catalog: open guard=1 en0=0' in t,
       store_requested='P1catalog: open guard=1 en0=1' in t,settings_requested='P1catalog: settings guard=1 en0=1' in t,
       storefront=[dict(zip(['present','region','identifier'],map(int,m))) for m in re.findall(
           r'^P1catalog: storefront present=([01]) region=([01]) identifier=([01])$',t,re.M)],
       credentials_tested_by_probe=False,downloads_tested_by_probe=False)
def report(n):
    doc=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    run=PRIVATE/'runs'/doc['run'];trial=P/f'out/validated/ios-{n}'
    check(run.resolve()==run and (run/'catalog').is_file() and doc['manual_return_verified'] and
          doc['installed_source']['data']=='ram' and doc['returned_store']['installed_slot_verified']
          and not doc['kernel_panic_in_received_log'],'requires completed RAM run')
    blob=unpack_xnup((run/'ios.xnup').read_bytes())
    for k,file,f in (('kernel','kernel.macho','kernel_sha256'),('ramdisk','root-audio.apfs','root_sha256')):
        check(blob[k]==(trial/file).read_bytes() and hashlib.sha256(blob[k]).hexdigest()==doc[f],'wrong inputs')
    args=blob['cmdline'].rstrip(b'\0').split()
    check(set(blob)=={'kernel','ramdisk','p1map','cmdline'} and
          all(args.count(k)==1 for k in (b'ufs_write=0',b'p1_join=1',b'modem=0')),'wrong boot mode')
    t,c=continuous(reads(run,run));data=parse(t)
    if 'product' in data:
        check(not (run/'account-panel').exists() and not data['settings_requested'] and b'p1_ui_guard=2' in args and
              not any(a.startswith(b'touch_lat=') for a in args) and data['trace_disabled'] and data['guarded'] and
              not data['position_records'] and not data['physical_takeover'],'invalid anonymous product session')
    if (run/'account-panel').exists():
        check(b'p1_ui_guard=2' in args and not any(a.startswith(b'touch_lat=') for a in args)
              and data['trace_disabled'] and data['guarded'] and not data['position_records'],'input traces active')
    data.update(trial=n,run=run.name,root_sha256=doc['root_sha256'],kernel_sha256=doc['kernel_sha256'],coverage=c,
       returned_store=doc['returned_store'],limits=['Only the first continuous USB interval is counted.',
        'A network response or a settings launch is not evidence of sign-in or a rendered product.'])
    write_json(ROOT/f'evidence/p1/catalog-{n}.json',data)
    return data
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('number',type=int)
    d=report(ap.parse_args().number)
    print({k:d[k] for k in ('trial','complete_sequence','bag_header_count','pages_item_count','embedded_lookup_failures','storefront','settings_requested')})
