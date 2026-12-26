"""Reinstate the original 20F66 IDS app and its on-demand job in a test image."""
import argparse,hashlib,json,os,plistlib,shutil,stat,subprocess,tempfile
from pathlib import Path
from snapshot import ROOT,check
from pack_ram import P
from ios_images import digest
from store_root import U
from store_recovery import write_json

C=U.parent
CACHE=P/'private/apple-services/20F66-stock'
REL=Path('System/Library/PrivateFrameworks/IDS.framework/identityservicesd.app')
PLIST=Path('System/Library/LaunchDaemons/com.apple.identityservicesd.plist')
SOURCE=C/'sysimage/rootfs.dmg'
IMAGE='64354ba3475d3c34d6fc531f75585a7b24af0fdb7a3a8a2bdf95c7f351a3f290'
PROGRAM='57d754da4814fd6d60e09ee5119d811ad68ab93fc54489ec4d55d6a2e06e2b50'
FILES='c87906c691d9946c9dd459d0f08ef4fb53b24a84425f0ef3a78c902cd727a6a9'
JOB='4b8e0cc764f49d92968883b0debafb7c915254c5f2c0f1dd76adb2cffb52e6fb'
def files(base,staged=False):
    rows={}
    check(base.resolve()==base and base.is_dir(),'invalid IDS bundle')
    for f in [base,*base.rglob('*')]:
        check(not f.is_symlink() and (f.is_file() or f.is_dir()),'unexpected app bundle entry')
        if f.is_file():rows[f.relative_to(base).as_posix()]=digest(f)
        if staged:
            mode=0o755 if f.is_dir() or f==base/'identityservicesd' else 0o644
            check(stat.S_IMODE(f.stat().st_mode)==mode,'invalid bundle mode')
    check(len(rows)==170 and hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()==FILES and
          rows.get('identityservicesd')==PROGRAM,'20F66 identityservicesd.app differs')
    return rows
def stock(base=CACHE):
    check((base/PLIST).resolve()==base/PLIST and digest(base/PLIST)==JOB and
          (base/PLIST).read_bytes()==(C/'sysimage/rootfs'/PLIST).read_bytes(),'unexpected IDS launch job')
    app=base/REL
    rows=files(app)
    original=U/'sysroot-radio'/REL
    check(original.is_dir() and not os.path.lexists(original/'identityservicesd') and
          all(not p.is_symlink() and (not p.is_file() or rows.get(str(p.relative_to(original)))==digest(p))
              for p in original.rglob('*')),'different resident IDS resources')
    i=plistlib.loads((app/'Info.plist').read_bytes())
    check(i['CFBundleExecutable']=='identityservicesd' and i['CFBundleIdentifier']=='com.apple.identityservicesd' and
          i['MinimumOSVersion']=='16.5','unexpected IDS program')
    j=plistlib.loads((base/PLIST).read_bytes())
    check(j['Label']==i['CFBundleIdentifier'] and j['UserName']=='mobile' and
          j['ProgramArguments']==['/'+str(REL/'identityservicesd')] and len(j['MachServices'])==7 and
          'com.apple.identityservicesd.embedded.auth' in j['MachServices'],'unexpected Mach services')
    return j
def job():
    j=stock()
    for key in ('RunAtLoad','KeepAlive','StartInterval','StartCalendarInterval','WatchPaths','QueueDirectories',
                'StartOnMount','LaunchEvents'):j.pop(key,None)
    # Preserve the stock program, user and Mach services. No added logging
    # of accounts, credentials, transaction contents or IDS data.
    return plistlib.dumps(j,fmt=plistlib.FMT_BINARY)
def extract():
    v=json.loads((ROOT/'evidence/p1/ipsw.json').read_bytes())
    m=v['members']['rootfs.dmg']
    check(v['build']=='20F66' and v['device_class']=='d22ap' and m['member']=='096-04088-077.dmg' and
          SOURCE.resolve()==SOURCE and SOURCE.stat().st_size==m['size'] and digest(SOURCE)==m['sha256']==IMAGE,
          'unexpected iOS system input')
    CACHE.parent.mkdir(parents=True,mode=0o700,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=CACHE.parent,prefix='.ids-') as tmp:
        path=Path(tmp)
        subprocess.run(['7z','x','-y',str(SOURCE),str(REL),str(PLIST)],cwd=path,check=True,stdout=subprocess.DEVNULL)
        stock(path)
        if not CACHE.exists():shutil.copytree(path,CACHE)
        stock()
    info=dict(build=v['build'],archive_sha256=v['archive_sha256'],member=m['member'],dmg_sha256=IMAGE,
              manifest_sha256=FILES,job_sha256=JOB,program_sha256=PROGRAM,files=170,
              program_bytes=(CACHE/REL/'identityservicesd').stat().st_size,program_missing_from_original=True,
              on_demand_mach_services=7,account_access_tested=False)
    write_json(ROOT/'evidence/p1/ids-resources-20F66.json',info)
    print('Verified archived DMG, unmodified app and original launch job',info['program_bytes'])
def validate(tree):
    check(tree.resolve()==tree and tree.is_dir(),'invalid IDS overlay')
    files(tree/REL.name,True)
    f=tree/'LaunchDaemons'/PLIST.name
    check(f.resolve()==f and f.read_bytes()==job() and stat.S_IMODE(f.stat().st_mode)==0o644,'wrong on-demand configuration')
    check(digest(tree/'sbin/init')==digest(P/'out/probes/init-catalog') and
          b'P1ids: stock bundle' in (tree/'sbin/init').read_bytes(),'missing mount support')
def stage(tree):
    check(tree==U/'root-audio' and tree.resolve()==tree and not os.path.lexists(tree/REL.name) and
          not os.path.lexists(tree/'LaunchDaemons'/PLIST.name) and (tree/'bin/catalog').is_file(),'catalog tree only')
    if not CACHE.exists():extract()
    j=job()
    dest=tree/REL.name
    shutil.copytree(CACHE/REL,dest)
    for p in [dest,*dest.rglob('*')]:p.chmod(0o755 if p.is_dir() or p==dest/'identityservicesd' else 0o644)
    f=tree/'LaunchDaemons'/PLIST.name
    with f.open('xb') as stream:stream.write(j)
    f.chmod(0o644);validate(tree)
    print('Staged stock IDS framework app, 170 files on demand')
if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--stage',type=Path)
    a=ap.parse_args()
    if a.stage:stage(a.stage.absolute())
    else:extract()
