"""Match a user-confirmed alert to the nearest captured counters, without exporting OCR text or logs."""
import argparse,json,os,re,subprocess,tempfile
from pathlib import Path
import catalog_device as catalog
import field_link as link
from snapshot import PRIVATE,ROOT,check
from store_recovery import write_json

SERVICES=('akd','accountsd','amsaccountsd','identityservicesd','appstored','storekitd','Preferences','AppStore')
def window(before,at_alert,final):
    check(before and at_alert.startswith(before) and final.startswith(at_alert) and len(at_alert)>len(before),
          'snapshots need an uninterrupted common prefix')
    phases={}
    for key,fragment in (('before_hand_off',before),('to_alert',at_alert[len(before):]),('after_alert',final[len(at_alert):])):
        info=catalog.parse(fragment)
        net=[list(map(int,x)) for x in link.NET.findall(fragment)]
        phases[key]=dict(snapshots=len(net),last_counter=net[-1] if net else None,
            link_down_events=sum(int(x[0])!=1 for x in link.CHANGE.findall(fragment)),
            fairplayd_lookups_failed=info['services']['fairplayd']['failed_lookups'],
            abnormal_exits={k:info['services'][k]['abnormal_exits'] for k in SERVICES},
            url_error_records=fragment.count('NSURLErrorDomain'),
            cfnetwork_error_records=fragment.count('kCFErrorDomainCFNetwork'))
    a=phases['before_hand_off']['last_counter'];b=phases['to_alert']['last_counter']
    check(a and b and all(x<=y for x,y in zip(a[1:],b[1:])),'missing or reversed packet snapshot')
    return dict(intervals=phases,delta_to_alert=dict(zip(('sent','received','dropped_out','dropped_in'),
        (y-x for x,y in zip(a[1:],b[1:])))))

def classify(path):
    check(path.resolve()==path and path.is_file() and not path.stat().st_mode&0o077,'non-private input')
    with tempfile.TemporaryDirectory() as temp:
        exe=Path(temp)/'match'
        subprocess.run(['swiftc','-O',ROOT/'p1/src/account-alert.swift','-o',exe],check=True,timeout=90)
        result=subprocess.run([exe,path],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=120)
        check(result.returncode==0 and result.stdout==b'verification_failed_mid_invalid\n','no exact known alert')
    return 'verification_failed_mid_invalid'

def report(n,file):
    check(re.fullmatch(r'screen-user-[0-9]{12}\.png',file) and 0<n<=999,'invalid capture')
    info=catalog.report(n)
    r=PRIVATE/'runs'/info['run']
    shot=r/file
    check((r/'account-panel').is_file() and (r/'manual-sign-in').is_file() and
          info['trace_disabled'] and info['physical_takeover'] and not info['position_records'] and
          info['settings_requested'] and info['coverage']['entire_live_history'],'interactive private panel required')
    fs=link.reads(r,r)
    index=next(i for i,f in enumerate(fs) if f.stat().st_mtime_ns>shot.stat().st_mtime_ns)
    check(0<index<len(fs)-1 and fs[index].stat().st_mtime-shot.stat().st_mtime<4,'no adjoining snapshot')
    parts=[]
    for group in (fs[:index],fs[:index+1],fs):
        text,c=link.continuous(group)
        check(c['entire_live_history'],'incomplete capture')
        parts.append(text)
    check('p1ui-owner: physical input' not in parts[0] and 'p1ui-owner: physical input' in parts[1],'wrong input interval')
    stats=window(*parts)
    clocks=set(map(int,re.findall(rb'P1 clock: PM8150 calibrated UTC=(\d+)',(r/'kernel.log').read_bytes())))
    check(len(clocks)==1,'missing RTC marker')
    utc=clocks.pop()
    start=float((r/'interactive-start').read_bytes())
    stats.update(trial=n,run=r.name,alert=classify(shot),coverage=info['coverage'],
        rtc_seconds_from_run_request=round(utc-start,3),first_usb_seconds_from_run_request=round(fs[0].stat().st_mtime-start,3),
        clock_inside_boot_window=bool(start-1<=utc<=fs[0].stat().st_mtime+1),
        physical_input=True,position_records=0,sign_in_success=False,root_cause_identified=False,
        limits=['Observations span takeover and the error dialog, not individual authentication requests.',
          'Only aggregate driver counters and fixed service events. Standard account logs were suppressed.',
          'No inference about the validity of credentials, device enrollment or Store downloads.'])
    write_json(ROOT/f'evidence/p1/account-alert-{n}.json',stats)
    return stats

if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('number',type=int);ap.add_argument('file')
    a=ap.parse_args()
    d=report(a.number,a.file)
    print(d['alert'],d['delta_to_alert'],'clock_inside_boot_window',d['clock_inside_boot_window'])
