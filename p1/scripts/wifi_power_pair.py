"""Compare two powered association runs with the same kernel, volumes and link profile."""
import argparse,hashlib,json,os
from snapshot import ROOT,PRIVATE,check
from pack_ram import unpack_xnup
import wifi_trace as trace
from store_recovery import write_json

def config(x):
    args=x['cmdline'].rstrip(b'\0').split()
    check(set(x)=={'cmdline','kernel','p1map','ramdisk'} and
          all(k.count(b'=')==1 for k in args) and len(args)==len({k.split(b'=')[0] for k in args}),
          'invalid payload')
    fields=dict(k.split(b'=',1) for k in args)
    check(fields.get(b'p1rtc') and b'epoch' not in fields and
          all(fields.get(k)==v for k,v in ((b'p1_join',b'1'),(b'ufs_write',b'0'),(b'modem',b'0'),
            (b'ipa_preboot',b'2'),(b'wifi_file',b'0'),(b'p1_rmtfs',b'1'))),'different experiment type')
    fields.pop(b'p1rtc')
    policy=fields.pop(b'wifi_tx_auto',None)
    check(policy in (None,b'1'),'unrecognized Wi-Fi option')
    return fields,policy is not None

def same(a,b):
    c,ca=config(a);d,cb=config(b)
    check(not ca and cb and c==d and all(a[k]==b[k] for k in ('p1map','kernel','ramdisk')),
          'inputs differ outside the clock and power switch')
    return hashlib.sha256(a['p1map']).hexdigest()

def data(n):
    root=ROOT/'evidence/p1'
    def read(k):return json.loads((root/f'{k}-{n}.json').read_bytes())
    t=trace.report(n)
    w=read('wifi-bands');r=read('field-link');e=read('ios')
    check(e['manual_return_verified'] and e['returned_store']['installed_slot_verified'] and
          not e['kernel_panic_in_received_log'] and e['complete_final_log'],'unverified return')
    check(all(v['run']==e['run'] and v['coverage']==t['coverage'] and v['kernel_sha256']==e['kernel_sha256'] and
           v['root_sha256']==e['root_sha256'] for v in (w,t,r)) and t['coverage']['entire_live_history'],
           'partial or inconsistent device window')
    check(w['command_results']==[0] and w['station_results']==[0] and len(t['intervals'])==len(w['joins'])==
          len(t['management'])==len(t['selection'])==1 and t['selection'][0]['found'] and
          w['probe_finished'] and w['attempts']==24 and t['intervals'][0]['requests']==24,
          'needs one full accepted session')
    j=w['joins'][0];m=t['management'][0];fw=t['intervals'][0]
    check(m['regd_applied'] and m['unset']==t['firmware_power_comparison'] and
          (m['unset'] or m['explicit_limit_dbm']==0) and m['frequency_mhz']==j['frequency_mhz'],
          'unexpected driver policy')
    x=unpack_xnup((PRIVATE/'runs'/t['run']/'ios.xnup').read_bytes())
    check(hashlib.sha256(x['kernel']).hexdigest()==e['kernel_sha256'] and
          hashlib.sha256(x['ramdisk']).hexdigest()==e['root_sha256'] and
          config(x)[1]==t['firmware_power_comparison'],'unverified kernel or APFS')
    profile={k:j[k] for k in ('channel','frequency_mhz','width_mhz','center_mhz','legacy_rate_mask','ht','vht','rx_streams')}
    profile.update({k:m[k] for k in ('channel_max','channel_reg_max')})
    return x,profile,dict(trial=n,run=t['run'],kernel=e['kernel_sha256'],root=e['root_sha256'],
        coverage=t['coverage'],signal_range_dbm=r['signal_min_max_dbm'],first_dbm=j['initial_dbm'],
        routes=r['route_samples'],routes_with_signal=r['route_with_rssi'],management_attempts=len(m['samples']),
        site_responses={k:v['http'] for k,v in w['sites'].items()},http_responses=w['http_responses'],
        requests=w['attempts'],firmware_down=r['firmware_down'],limit_unset=m['unset'],
        htt_first=fw['htt_start'],htt_last=fw['htt_end'],max_pending=fw['max_sampled_pending'],
        unicast_pauses=len(j['unicast_plateaus']))

def report(a,b):
    left,lp,ld=data(a);right,rp,rd=data(b)
    sha=same(left,right);check(lp==rp,'different link profiles')
    doc=dict(explicit_zero=ld,firmware_default=rd,identical_link_profile=lp,map_sha256=sha,
             same_kernel_and_ramdisk=True,only_other_difference='boot time',
             limits=['Same channel and link capabilities do not identify an access point. No credentials or BSSIDs retained.',
                     'Sequential trials. Interference, background traffic and remote service behavior can change.',
                     'HTTPS statuses include redirects. No acoustic results, radiated power measurement or native store transaction.'])
    write_json(ROOT/f'evidence/p1/wifi-power-pair-{a}-{b}.json',doc)
    print('controlled profiles',lp,'responses',ld['http_responses'],rd['http_responses'])
if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('zero',type=int);ap.add_argument('automatic',type=int)
    a=ap.parse_args();report(a.zero,a.automatic)
