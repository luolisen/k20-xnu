"""Retain each assembled boot-volume tree beside its case-sensitive sources.

An archived tree is accepted only after a full mkapfs replay matches the
specified private store package. Never extract it from the packaged APFS.
"""
import argparse,os,subprocess,sys,tempfile
from pathlib import Path
from pack_ram import S,P
from snapshot import ROOT,check
from ios_images import digest
from store_recovery import write_json
import store_package as pkg

U=Path('/Volumes/K20P1Build/build/userland')
POOL=U/'.store-inputs'
def tree_for(meta):
    path=POOL/meta['record']['root_sha256']
    check(not path.is_symlink(),'unsafe immutable boot input')
    return path if path.is_dir() else U/'root-store'
def matches_image(tree,image):
    check(tree.resolve()==tree and tree.is_dir(),'unsafe boot tree')
    check(not list((tree/'fw').glob('nv-*')) and not (tree/'fw/network').exists(),'private firmware input')
    check(image.name in ('root-store.apfs','root-metal.apfs','root-perf.apfs','root-camcycle.apfs','root-camwatch.apfs','root-camgesture.apfs','root-audio.apfs','root-device.apfs','root-camfront.apfs') and image.is_file() and
          image.resolve()==image,'unexpected boot volume')
    with tempfile.TemporaryDirectory(prefix='store-input-',dir=P/'out/rebuild') as work:
        out=Path(work)/image.name
        subprocess.run([sys.executable,S/'tools/apfs/mkapfs.py','-z','--plain','fw','--time','1683900000',
            '-o',out,'redwood='+str(tree)],check=True,stdout=subprocess.DEVNULL)
        return digest(out)==digest(image)
def repack(tree,base):
    return matches_image(tree,base/'root-store.apfs')
def preserve(run):
    base,meta=pkg.verify(run,False)
    POOL.mkdir(mode=0o700,exist_ok=True)
    check(POOL.resolve()==POOL and POOL.stat().st_uid==os.getuid() and not POOL.stat().st_mode&0o077,'unsafe pool')
    dst=POOL/meta['record']['root_sha256']
    if not dst.exists():
        check(not dst.is_symlink(),'unsafe root archive')
        for tree in [U/'root-store',*sorted(U.glob('.prior-diag.*/root'))]:
            jobs=tree/'etc/rc.jobs'
            if not jobs.is_file() or b'K20-P1-store' not in jobs.read_bytes():continue
            if not repack(tree,base):continue
            with tempfile.TemporaryDirectory(dir=POOL,prefix='.incoming-') as tmp:
                copy=Path(tmp)/'tree'
                # Preserve file modes, symbolic links and case exactly.
                subprocess.run(['/bin/cp','-a',tree,copy],check=True)
                check(repack(copy,base) and not dst.exists(),'copy did not replay')
                copy.rename(dst)
            break
    check(dst.is_dir() and dst.resolve()==dst and repack(dst,base),'no source tree reproduces '+run)
    report=dict(package=run,root_sha256=dst.name,byte_identical=True,
                source='assembled userland tree',rebuilt_from_files=True,device_access=False)
    write_json(ROOT/f'evidence/p1/store-root-{run}.json',report)
    print('boot-volume source matched',run,dst.name[:16],flush=True)
if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('packages',nargs='+')
    for run in ap.parse_args().packages:preserve(run)
