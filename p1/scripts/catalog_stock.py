"""On-demand, unchanged 20F66 system program for the anonymous RAM catalog workload."""
import argparse,json,os,plistlib,shutil,stat,subprocess,tempfile
from pathlib import Path
from snapshot import ROOT,check
from ios_images import digest
from pack_ram import P
from store_root import U
from store_recovery import write_json
import ids_bundle as ids

CACHE=P/'private/apple-services/20F66-catalog'
PROGRAM=Path('usr/sbin/fairplayd.H2')
PLIST=Path('System/Library/LaunchDaemons/com.apple.fairplayd.H2.plist')
BINARY=Path('sbin')/PROGRAM.name
DAEMON=Path('LaunchDaemons')/PLIST.name
BINARY_SHA='e3eab59230aea545ed6a46ec058fa73ac30345c3d1e7adda379116bf818b07bb'
PLIST_SHA='88d23f3e1acbea6cb31bee058d04a994f058f27334ac223b085bb37efd57692b'

def verify_stock(folder):
    for name,h in ((PROGRAM,BINARY_SHA),(PLIST,PLIST_SHA)):
        f=folder/name
        check(f.resolve()==f and f.is_file() and digest(f)==h,'wrong original '+name.name)
    check((folder/PROGRAM).stat().st_size==19316144 and
          not os.path.lexists(U/'sysroot-radio'/PROGRAM) and
          digest(ids.C/'sysimage/rootfs'/PLIST)==PLIST_SHA,'different system input')
    j=plistlib.loads((folder/PLIST).read_bytes())
    check(j['Label']=='com.apple.fairplayd.H2' and j['Program']=='/'+str(PROGRAM) and
          j['UserName']==j['GroupName']=='mobile' and j['KeepAlive'] is True and
          set(j['MachServices'])=={'com.apple.fairplayd','com.apple.fairplayd.versioned','com.apple.unfreed'}
          and 'EnvironmentVariables' not in j,'different launch job')
    return j

def extract():
    doc=json.loads((ROOT/'evidence/p1/ipsw.json').read_bytes())
    m=doc['members']['rootfs.dmg']
    check(doc['build']=='20F66' and doc['device_class']=='d22ap' and
          m['member']=='096-04088-077.dmg' and ids.SOURCE.resolve()==ids.SOURCE and
          ids.SOURCE.stat().st_size==m['size'] and digest(ids.SOURCE)==m['sha256']==ids.IMAGE,
          'unexpected 20F66 image')
    CACHE.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    with tempfile.TemporaryDirectory(dir=CACHE.parent,prefix='.catalog-') as name:
        tmp=Path(name)
        subprocess.run(['7z','x','-y',ids.SOURCE,PROGRAM,PLIST],cwd=tmp,check=True,stdout=subprocess.DEVNULL)
        verify_stock(tmp)
        if not CACHE.exists():shutil.copytree(tmp,CACHE)
        verify_stock(CACHE)
    write_json(ROOT/'evidence/p1/catalog-stock-20F66.json',
        dict(build=doc['build'],dmg_sha256=m['sha256'],program_sha256=BINARY_SHA,job_sha256=PLIST_SHA,
             program_bytes=(CACHE/PROGRAM).stat().st_size,program_missing_on_system=True,
             stock_program_preserved=True,job_changes=['Program','KeepAlive'],ram_only=True,
             authentication_attempted=False,storefront_verified=False))

def job():
    j=verify_stock(CACHE)
    # The mounted system is read-only. Use the RAM volume directly and
    # request launch only on demand, avoiding a continuous restart on exit.
    j['Program']='/redwood/'+str(BINARY)
    del j['KeepAlive']
    return plistlib.dumps(j,fmt=plistlib.FMT_BINARY)

def check_files(tree):
    check(tree.resolve()==tree and tree.is_dir(),'unsafe catalog tree')
    for rel,mode in ((BINARY,0o755),(DAEMON,0o644)):
        p=tree/rel
        check(p.resolve()==p and p.is_file() and stat.S_IMODE(p.stat().st_mode)==mode,'bad catalog modes')
    check(digest(tree/BINARY)==BINARY_SHA and (tree/DAEMON).read_bytes()==job(),
          'unexpected program or job')
    check(b'fairplay' not in (tree/'etc/inject.conf').read_bytes().lower() and
          not os.path.lexists(tree/'lib/libhakios.fairplay.dylib') and
          (tree/'etc/rc.jobs').read_bytes()==(ROOT/'p1/src/rc-catalog').read_bytes() and
          (tree/'identityservicesd.app/identityservicesd').is_file(),'anonymous stock service only')

def selected(tree):
    binary=os.path.lexists(tree/BINARY)
    check(binary==os.path.lexists(tree/DAEMON),'incomplete stock catalog workload')
    return binary

def stage(tree):
    check(tree==U/'root-audio' and tree.resolve()==tree and not selected(tree) and
          (tree/'bin/catalog').is_file(),'temporary catalog image only')
    ids.validate(tree)
    if not CACHE.exists():extract()
    content=job()
    with (tree/DAEMON).open('xb') as f:f.write(content)
    (tree/DAEMON).chmod(0o644)
    with (tree/BINARY).open('xb') as f:f.write((CACHE/PROGRAM).read_bytes())
    (tree/BINARY).chmod(0o755)
    check_files(tree)
    print('20F66 service verified, unchanged executable, anonymous on-demand job')

if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--stage',type=Path)
    a=ap.parse_args()
    if a.stage:stage(a.stage.absolute())
    else:extract()
