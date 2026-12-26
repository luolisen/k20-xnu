"""Only open URLs actually present in the local 20F66 shared cache."""
from pathlib import Path
import sys,json,mmap,re
from snapshot import ROOT,check

def name_evidence(text):
    """Live USB log snapshots overlap. Preserve contradictory samples, never names."""
    def values(pattern,keys):
        rows=set(re.findall(r'p1name: '+pattern+r'(?=\s|$)',text))
        return [dict(zip(keys.split(),map(int,row))) for row in sorted(rows)]
    available=values(r'framework=1 read=([01]) write=([01]) ramfs=([01]) grant=([01])',
                     'read write ramfs grant')
    samples=values(r'sample=([0-5]) computer=([0-2]) host=([0-2]) assigned=([0-2]) model=([0-2])',
                   'sample computer host assigned model')
    checks=values(r'check=([0-5]) fallback=([01]) empty=([01])','sample fallback empty')
    writes=values(r'created=([01]) name=([01]) local=([01]) committed=([01]) applied=([01])',
                  'created name local committed applied')
    fresh=values(r'fresh valid=([01]) computer=([0-2]) host=([0-2]) dynamic=([0-2]) local=([0-2]) assigned=([0-2])',
                 'valid computer host dynamic local assigned')
    locked=values(r'locked=([01]) valid=([01]) computer=([0-2]) host=([0-2]) eligible=([01])',
                  'locked valid computer host eligible')
    complete=([s['sample'] for s in samples]==list(range(6)) and len(available)==1
              and bool(available[0]['read']) and 'p1name: framework=0' not in text and len(writes)<=1)
    if checks:
        complete=complete and [v['sample'] for v in checks]==list(range(6))
        default=complete and all(v['fallback'] and v['empty'] for v in checks[:2])
    else:
        default=complete and not samples[1]['assigned']
    allowed=(complete and all(available[0].values()) and default and
             all(not s['computer'] and not s['host'] for s in samples[:2]))
    applied=bool(allowed and writes and all(writes[0].values()))
    if locked or fresh:
        applied=(applied and locked==[dict(locked=1,valid=1,computer=0,host=0,eligible=1)] and
                 'p1name: unlocked=1' in text and 'p1name: unlocked=0' not in text)
    persisted=bool(len(fresh)==1 and fresh[0]['valid'] and fresh[0]['computer']==fresh[0]['host']==2)
    return dict(framework_failed='p1name: framework=0' in text,capabilities=available,
                samples=samples,checks=checks,operations=writes,complete=complete,
                preference_lock=locked,fresh_process=fresh,preferences_readback=persisted,
                initialization_applied=applied,
                sc_readback=applied and all(s['computer']==s['host']==2 for s in samples[-2:]),
                assigned_readback=applied and all(s['assigned']==2 for s in samples[-2:]))

def store_name_evidence(text):
    """Report initialization and preservation separately, with no user-selected names."""
    doc=name_evidence(text)
    def unique(pattern):
        return sorted(set(tuple(map(int,x)) for x in re.findall(r'p1name: '+pattern+r'(?=\s|$)',text)))
    scope=unique(r'store bus=([0-3]) checked=([01])')
    existing=unique(r'existing valid=([01]) computer=([0-2]) host=([0-2])')
    bus=scope[0][0] if len(scope)==1 and scope[0][1] and scope[0][0] in (2,3) else 0
    fresh=doc['fresh_process']
    verified=bool(bus and not doc['framework_failed'] and len(fresh)==1 and fresh[0]['valid'] and
                  'p1name: exec verification failed' not in text)
    before=existing[0][1:] if len(existing)==1 and existing[0][0] else None
    writes=doc['operations']
    unchanged=bool(verified and before and any(before) and not writes and not doc['preference_lock'] and
                  before==(fresh[0]['computer'],fresh[0]['host']) and 'p1name: created=' not in text)
    applied=bool(verified and before==(0,0) and doc['preferences_readback'] and
                 doc['capabilities']==[dict(read=1,write=1,ramfs=0,grant=1)] and
                 [s['sample'] for s in doc['samples']]==[0,1] and
                 all(not s['computer'] and not s['host'] for s in doc['samples']) and
                 doc['checks']==[dict(sample=i,fallback=1,empty=1) for i in (0,1)] and
                 doc['preference_lock']==[dict(locked=1,valid=1,computer=0,host=0,eligible=1)] and
                 'p1name: unlocked=1' in text and 'p1name: unlocked=0' not in text and
                 len(writes)==1 and all(writes[0].values()))
    return dict(bus=bus,existing=list(before) if before else None,fresh=fresh,commits=writes,
                initialized=applied,preserved=unchanged,raphael=bool(verified and doc['preferences_readback']))

def verify(path):
    root=Path('/Volumes/K20P1Build/build/sysimage')
    refs={'Bluetooth':'09','WIFI':'03','DISPLAY':'11','BATTERY_USAGE':'11'}
    urls=re.findall(r'^/redwood/bin/battery_test open (\S+)$',path.read_text(),re.M)
    check(urls==['prefs:root='+k for k in refs],'unverified Settings URL')
    for key,file in refs.items():
        f=root/('20F66__iPhone10,3_6/dyld_shared_cache_arm64.'+file)
        with f.open('rb') as fp,mmap.mmap(fp.fileno(),0,access=mmap.ACCESS_READ) as m:
            check(m.find(('prefs:root='+key+'\0').encode())>=0,'missing Settings URL '+key)
    for bundle in ('WiFiSettings','BluetoothSettings'):
        check((root/f'rootfs/System/Library/PreferenceBundles/{bundle}.bundle/Info.plist').is_file(),'missing settings bundle')
    (ROOT/'evidence/p1/settings-inputs.json').write_text(json.dumps(dict(version='20F66',cache_members=refs,
       on_device_ui_tested=False),indent=2)+'\n')
    print('20F66 Settings URL and installed bundle sources passed')
if __name__=='__main__':verify(Path(sys.argv[1]))
