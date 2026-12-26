"""Offline graphics-only sibling of the original G8 build. Never activate a slot.

The only changed file in the boot tree is the GLES bridge. Preserve the
unmodified userland, factory data, G8 kernel and on-demand service options.
"""
import argparse,hashlib,json,os,shutil,stat,subprocess,tempfile
from pathlib import Path
from snapshot import ROOT,check
from pack_ram import P
from ios_images import digest
from store_root import U,POOL,tree_for,matches_image
from store_recovery import write_json
import gl_desktop,gl_refresh,store_package as pkg
G7=gl_refresh.BASE
G8='20261221T171708Z'
BRIDGE=gl_refresh.BRIDGE
E=ROOT/'evidence/p1'
CANDIDATE=P/'out/probes/p1.refresh.gl.dylib'
def difference(base,changed):
    def files(tree):
        ans={}
        for p in tree.rglob('*'):
            name=p.relative_to(tree).as_posix()
            check(p.is_symlink() or p.is_file() or p.is_dir(),'special file')
            ans[name]=(p.lstat().st_mode,os.readlink(p) if p.is_symlink() else digest(p) if p.is_file() else None)
        return ans
    a,b=files(base),files(changed)
    check(a.keys()==b.keys() and [k for k in a if a[k]!=b[k]]==[BRIDGE] and a[BRIDGE][0]==b[BRIDGE][0]
          and stat.S_ISREG(a[BRIDGE][0]) and not stat.S_ISLNK(b[BRIDGE][0]),'changes outside the GL bridge')
    return dict(unchanged=len(a)-1,changed=BRIDGE,g7=a[BRIDGE][1],refresh=b[BRIDGE][1],
         other_sha256=hashlib.sha256(json.dumps(sorted((k,v) for k,v in a.items() if k!=BRIDGE)).encode()).hexdigest())

def basis():
    base,meta=pkg.verify(G8,False)
    tree=tree_for(meta)
    check(meta['parent']==G7 and meta['record']['generation']==8 and tree.parent==POOL and
          pkg.camera_options(meta)==dict(rear_warmup=4,handset_av=True,motion=True,sense=True) and
          matches_image(tree,base/'root-store.apfs') and digest(tree/BRIDGE)==gl_desktop.reference()['g7'],
          'wrong G8 graphics reference')
    return base,meta,tree

def verify(tree):
    base,meta,original=basis()
    change=difference(original,tree)
    check(all(change[k]==v for k,v in gl_desktop.reference().items()) and
          b'P1refresh: attach rejected' in (tree/BRIDGE).read_bytes() and
          b'P1plane:' not in (tree/BRIDGE).read_bytes(),'wrong refresh bridge')
    return base,meta,change

def prepare(trials):
    """Only authorize assembly from a completed comparison, with no driver faults."""
    cpu=json.loads((E/'gl-refresh-221.json').read_bytes())
    gpu=json.loads((E/'metal-device-223.json').read_bytes())
    test=gl_desktop.compare(trials)
    check(cpu['device_tested'] and all(r['stale_reproduced'] and r['refresh_correct'] and
          r['g7']['unsignalled']['old_frame']==16 and r['refresh']['all']['samples']==26 for r in
          (cpu,gpu['interop'])) and gpu['interop']['refresh']['metal']['unchanged']==16 and
          all(not any(row[3].values()) and not row[2]['errors'] for row in test),'missing validated comparisons')
    base,meta,original=basis()
    check(CANDIDATE.resolve()==CANDIDATE and digest(CANDIDATE)==gl_desktop.reference()['refresh'],'stale build')
    active=U/'root-store'
    check(active.is_dir() and active.resolve()==active and (active/'etc/rc.jobs').is_file(),'missing preparatory tree')
    # Keep the previous tree for its own independent APFS rebuild.
    with tempfile.TemporaryDirectory(prefix='.graphics-',dir=U) as tmp:
        tree=Path(tmp)/'root'
        subprocess.run(['/bin/cp','-a',original,tree],check=True)
        dst=tree/BRIDGE
        check(dst.resolve()==dst and dst.stat().st_nlink==1,'unsafe bridge override')
        shutil.copyfile(CANDIDATE,dst)
        change=difference(original,tree)
        prior=Path(tempfile.mkdtemp(prefix='.prior-diag.',dir=U))/'root'
        active.rename(prior)
        try:tree.rename(active)
        except BaseException:
            prior.rename(active)
            raise
    write_json(E/'store-gl-profile.json',dict(**change,reference=G8,parent=G7,desktop_trials=trials,
        kernel_sha256=meta['record']['kernel_sha256'],device_written=False))
    return change

def kernel(package,opts,root,system):
    tree=U/'root-store'
    base,meta,change=verify(tree)
    evidence=json.loads((E/'store-gl-profile.json').read_bytes())
    check(evidence['reference']==G8 and package==evidence['parent']==G7 and
          all(evidence[k]==v for k,v in change.items()) and matches_image(tree,root) and
          meta['record']['system_sha256']==digest(system) and pkg.camera_options(meta)==opts and
          digest(base/'kernel.macho')==evidence['kernel_sha256'],'graphics-only candidate mismatch')
    return base/'kernel.macho'

if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('comparisons',nargs='+',type=int)
    print(prepare(ap.parse_args().comparisons))
