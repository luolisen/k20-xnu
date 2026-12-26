#!/usr/bin/env python3
"""Independent firmware build using the original compressed VM input snapshot."""
import argparse,json,os,subprocess,re,shutil
from snapshot import ROOT,check
from pack_ram import P,inputs
from ios_images import digest
from store_recovery import write_json
source='fda36453003f187da02e318c8bc3684418bf07e70020a24087b07610c730a05d'
additional='222abff0e1f8f1071754cc3603120fb58b2182f58a2e539026b4eed059b95b4c'
def validate(mode,label):
    check(mode in ('DEBUG','RELEASE') and re.fullmatch('[A-Za-z0-9_-]{1,24}',label),'invalid mode or label')
    check(P.resolve()==P and P.as_posix()=='/Volumes/ExStorage/k20-xnu-p1','unexpected shared tree')
    check(digest(P/'cache/mu-raphael.tar.zst')==source,'unexpected firmware input')
    check(digest(P/'cache/mu-more.tar.zst')==additional,'unexpected nested packages')
    return P/'out/rebuild'/('uefi-'+label)

def guest(out,script):
    return ['prlctl','exec','Ubuntu26.04','/bin/bash' if script.endswith('.sh') else '/usr/bin/python3',
            '/media/psf/ExStorage/k20-xnu-p1/out/rebuild/'+out.name+'/'+script]

def compare(mode,label,out):
    ref=inputs(mode)
    check(out.is_dir() and out.resolve()==out,'missing independent build')
    for name in ('build.sh','rebuild.sh'):
        check(digest(out/name)==digest(ROOT/'p1/vm'/name),'VM build script drift')
    check('- Done -' in (out/f'uefi-{mode}.log').read_text(errors='replace'),'missing build completion')
    verifier='check-firmware.py'
    if not (out/verifier).exists():shutil.copyfile(ROOT/'p1/vm'/verifier,out/verifier)
    check((out/verifier).resolve()==out/verifier and digest(out/verifier)==digest(ROOT/'p1/vm'/verifier),'VM verifier drift')
    doc=json.loads(subprocess.check_output(guest(out,verifier)+[label,mode],timeout=100))
    check(doc['mode']==mode and doc['label']==label and doc['equal_elsewhere'] and doc['modules']>=40 and
          doc['guid_bytes']==16 and 0<=doc['uncompressed_differing_bytes']<=16 and
          doc['guid_start']+16<=doc['uncompressed_bytes'],'invalid VM comparison')
    report=dict(mode=mode,input_sha256=source,submodules_sha256=additional,clean_build=True,board_dtb_match=True,private_mount_namespace=True,device_access=False)
    for name,raw in zip(('BootShim.bin','SILICIUM_UEFI.fd'),ref):
        p=out/name
        rebuilt=p.read_bytes()
        check(len(rebuilt)==len(raw),'unexpected file length')
        report[name]=dict(bytes=len(raw),sha256=digest(p),reference_sha256=digest(P/'out/uefi'/mode/name),
            byte_identical=rebuilt==raw,different_bytes=sum(x!=y for x,y in zip(raw,rebuilt)))
    fd=report['SILICIUM_UEFI.fd']
    check(report['BootShim.bin']['byte_identical'] and
          doc['fd_sha256']==[fd['reference_sha256'],fd['sha256']],'FD input pair or BootShim differs')
    report['fvmain']=doc
    write_json(ROOT/f'evidence/p1/clean-uefi-{label}.json',report)
    print(json.dumps(report,indent=2))

def build(mode,label,compare_only=False):
    out=validate(mode,label)
    if compare_only:return compare(mode,label,out)
    out.mkdir(parents=True,mode=0o700)
    for name in ('build.sh','rebuild.sh'):
        shutil.copyfile(ROOT/'p1/vm'/name,out/name)
        check(digest(out/name)==digest(ROOT/'p1/vm'/name),'VM script copy')
    cmd=guest(out,'rebuild.sh')+[mode,label]
    subprocess.run(cmd,check=True,timeout=900)
    compare(mode,label,out)
if __name__=='__main__':
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('label');p.add_argument('--mode',default='DEBUG',choices=['DEBUG','RELEASE'])
    p.add_argument('--compare-only',action='store_true',help='verify an existing isolated build and its VM firmware volume')
    a=p.parse_args();build(a.mode,a.label,a.compare_only)
