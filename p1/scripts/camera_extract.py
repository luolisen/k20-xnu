#!/usr/bin/env python3
"""Recreate both 20F66 arm64 exports from local, verified iOS inputs.

All Apple files stay in private scratch space. The report contains only
versioned identifiers, digests and facts checked against the original cache.
"""
import argparse,os,shutil,subprocess,tempfile
from pathlib import Path
from camera_abi import DSC,T,verify
from pack_ram import S
from snapshot import ROOT,check
from ios_images import digest
from store_recovery import write_json

SYMBOLS='791bcbc49a7d175d5625f927f0157cece242aeb46d53da0f22f8c7a1aa17bf51'
NAME='dyld_shared_cache_arm64'
def prepare(out):
    dmg=DSC.parent.parent/'cryptex-os.dmg'
    cache=out/'cache'
    cache.mkdir(mode=0o700)
    original=sorted(f for f in DSC.parent.glob(NAME+'*') if f.is_file())
    check(len(original)==43 and DSC in original and not any(f.name.endswith('.symbols') for f in original),
          'expected unmodified 43-member arm64 cache')
    for f in original:(cache/f.name).symlink_to(f)
    member='System/Library/Caches/com.apple.dyld/'+NAME+'.symbols'
    symbols=cache/(NAME+'.symbols')
    proc=subprocess.run(['7z','e','-y','-o'+str(cache),dmg,member],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    (out/'symbols.log').write_bytes(proc.stdout)
    if proc.returncode:
        check(proc.returncode==2 and b'ERROR: Unsupported Method : '+member.encode() in proc.stdout and
            proc.stdout.count(b'ERROR:')==1 and symbols.stat().st_size==0 and
            all(Path(str(symbols)+':com.apple.'+s).is_file() for s in ('decmpfs','ResourceFork')),
            'unexpected APFS compression or input')
        subprocess.run([S/'xnu-deps/host/bin/unzbm',symbols],check=True)
    check(symbols.is_file() and not symbols.is_symlink() and symbols.stat().st_size==591855616 and
          digest(symbols)==SYMBOLS and not list(cache.glob('*:com.apple.*')),'wrong symbol input')
    exe=out/'extract'
    source=ROOT/'p1/src/extract-camera-cache.c'
    subprocess.run(['clang','-fblocks','-O2','-Wall','-Wextra','-Werror',source,'-o',exe],check=True)
    for folder,base in [('dsc',DSC),('symbolicated',cache/NAME)]:
        dest=out/folder;dest.mkdir(mode=0o700)
        with (out/(folder+'.log')).open('xb') as log:
            subprocess.run([exe,base,dest],stdout=log,stderr=subprocess.STDOUT,check=True)
        print('extracted',folder,flush=True)
    report=verify(out)
    report.update(symbol_member_bytes=symbols.stat().st_size,cache_members=len(original),
                  helper_sha256=digest(source),replayed=True)
    return report

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--keep',action='store_true',help='populate a missing analysis directory for camera_abi.py')
    a=p.parse_args()
    T.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    check(T.parent.resolve()==T.parent and shutil.disk_usage(T.parent).free>9<<30,'need 9 GiB on the external build disk')
    if a.keep:check(not T.exists() and not T.is_symlink(),'analysis directory already exists')
    with tempfile.TemporaryDirectory(prefix='.camera-abi-',dir=T.parent) as tmp:
        out=Path(tmp)
        report=prepare(out)
        if a.keep:
            check(not T.exists() and not T.is_symlink(),'analysis directory changed')
            out.rename(T)
    write_json(ROOT/'evidence/p1/camera-extract-20F66.json',report)
    print('validated fresh exports and original cache',report['text_bytes'])
if __name__=='__main__':main()
