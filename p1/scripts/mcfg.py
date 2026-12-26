"""Fetch or stage the two firmware digests requested by MPSS. Never include NV."""
from pathlib import Path
import os,json,sys,shutil
from snapshot import check,PRIVATE,identity,save,adb,adbtext
from ios_images import digest,P
D=P/'private/mcfg'
FILES={'mcfg-hw.dig':'5df6e0e2761359d30a8275058e299fcc0381534545f55cf43e41983f5d4c9456',
       'mcfg-sw.dig':'b611e436f2f3f9ded70390a6f3db92c32b084bb4dfa24e23b221abd983962dce'}
def acquire():
    check(identity()==(PRIVATE/'pre-p1/.target').read_text(),'wrong handset')
    D.mkdir(exist_ok=True,mode=0o700)
    manifest={}
    for key in ('hw','sw'):
        src=f'/vendor/firmware_mnt/image/modem_pr/mcfg/configs/mcfg_{key}/mbn_{key}.dig'
        check(adbtext('readlink -f '+src)==src,'MCFG location')
        name=f'mcfg-{key}.dig'
        check(adbtext('sha256sum '+src).split()[0]==FILES[name],'MCFG does not match baseband')
        manifest[name]={'source':src,**save(D,name,adb('cat '+src),32,FILES[name])}
    (D/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
def stage(tree):
    fw=Path(tree).resolve()/'fw'
    check(fw.is_dir() and not fw.is_symlink() and not list(fw.glob('nv-*')),'unclean firmware staging')
    for name,h in FILES.items():
        p=D/name; out=fw/name
        check(p.resolve()==p and p.stat().st_size==32 and digest(p)==h,'verify MCFG')
        check(not out.is_symlink() and not out.exists(),'unexpected MCFG destination')
        shutil.copyfile(p,out);out.chmod(0o644)
        check(digest(out)==h,'MCFG copy')
if __name__=='__main__':
    os.umask(0o077)
    if sys.argv[1:]==['--fetch']:acquire()
    else:stage(sys.argv[1])
