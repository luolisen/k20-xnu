"""Stage verified offline GPU inputs and sealed boot trees for the Data archive.

No access to a phone, accounts or network. Preserve boot-time links inside
the tar without following them. Never extract to the active tree.
"""
import hashlib,json,os,shutil,stat,sys,tarfile,tempfile
from pathlib import Path
from snapshot import ROOT,PRIVATE,check
from pack_ram import S,P
from store_root import POOL,matches_image
from ios_images import digest
from store_recovery import write_json
import metal_probe as metal,metal_kernel

E=ROOT/'evidence/p1'
DEST=P/'out/handoff-drivers'
M=metal.OUT
def contents():
    metal.inputs()
    base=S/metal_kernel.V
    files=[metal.BRIDGE,metal.QC,metal.TURNIP,metal.kernel(),M/'m2vtest',M/'ios16.cross',
           M/'function_constant.air',M/'runtime_examples.air',M/'scanout_convert.air',
           P/'src/metal/metal2vulkan-555b13d5.tar.gz',P/'src/metal/rust-std-1.99.1-aarch64-apple-ios.tar.xz',
           P/'src/metal/build-bridge/Cargo.toml',P/'src/metal/build-bridge/Cargo.lock',
           P/'src/unixnu/scripts/data/adreno-compiler-inputs.json']
    for rel in ['metal2vulkan-lock.json','metal2vulkan-ios16.patch','kernel-overlay.json']:
        path=base/rel
        check(path.read_bytes()==metal_kernel.gitdata(metal_kernel.V+'/'+rel),'wrong bridge manifest')
        files.append(path)
    locked=json.loads((base/'metal2vulkan-lock.json').read_bytes())
    check(locked['commit']=='555b13d57e09bff70996a88cff64f1275256d5cf' and len(locked['source_changes'])==72,
          'runtime not pinned')
    for entry in locked['source_changes']:
        path=P/'src/metal/translator'/entry['path']
        check(path.resolve().is_relative_to(P/'src/metal/translator') and digest(path)==entry['after'],'translator differs')
        files.append(path)
    for crate in ('metal2vulkan','metal2vulkan-air','metal2vulkan-runtime'):
        src=P/'src/metal/translator/crates'/crate
        files += [src/'Cargo.toml',*sorted(src.rglob('*.rs'))]
    files+=sorted((P/'src/metal/userland/bridge').glob('*.rs'))
    return sorted(set(files))

def stage():
    DEST.mkdir(mode=0o700,exist_ok=True)
    check(DEST.resolve()==DEST and not (DEST/'metal').exists(),'GPU sources already staged')
    files=contents()
    manifest=json.loads((E/'metal-probe-inputs.json').read_bytes())
    check(digest(M/'m2vtest')==manifest['files']['bin/m2vtest'] and manifest['cross_expected'] and
          manifest['kernel_sha256']==digest(metal.kernel()),'mismatched active GPU probe')
    records={}
    with tempfile.TemporaryDirectory(dir=DEST) as tmp:
        target=Path(tmp)/'metal';target.mkdir(mode=0o700)
        for path in files:
            check(path.resolve()==path and path.is_file() and path.is_relative_to(P),'unsafe driver file')
            key=path.relative_to(P).as_posix()
            output=target/key;output.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            before=digest(path)
            shutil.copyfile(path,output)
            output.chmod(stat.S_IMODE(path.stat().st_mode)&0o700)
            check(before==digest(output)==digest(path),'failed driver copy')
            records[key]=dict(bytes=output.stat().st_size,sha256=before)
        write_json(target/'inputs.json',dict(source=metal_kernel.clean_kernel.BASE,files=records,
                   restore_root='private staging directory preserving work-relative names',probe=manifest))
        target.rename(DEST/'metal')
    return dict(files=len(records),bytes=sum(r['bytes'] for r in records.values()),index=digest(DEST/'metal/inputs.json'))

def tree(package):
    import re
    check(re.fullmatch('[0-9]{8}T[0-9]{6}Z',package),'invalid package')
    frozen=json.loads((E/f'store-root-{package}.json').read_bytes())
    folder=POOL/frozen['root_sha256']
    image=PRIVATE/'store'/package/'root-store.apfs'
    check(frozen['byte_identical'] and frozen['package']==package and digest(image)==frozen['root_sha256']
          and matches_image(folder,image),'boot tree failed independent replay')
    target=DEST/('tree-'+package+'.tar')
    check(DEST.resolve()==DEST and not target.exists(),'duplicate boot tree')
    items=sorted(folder.rglob('*'))
    with tempfile.TemporaryDirectory(dir=DEST) as tmp:
        output=Path(tmp)/target.name
        with tarfile.open(output,'x',format=tarfile.PAX_FORMAT,dereference=False) as tar:
            for f in items:
                check(f.is_symlink() or f.is_dir() or f.is_file(),'special file in boot tree')
                tar.add(f,arcname=f.relative_to(folder).as_posix(),recursive=False)
        with tarfile.open(output,'r:') as tar:
            for item,f in zip(tar,items,strict=True):
                check(item.name==f.relative_to(folder).as_posix() and item.mode==stat.S_IMODE(f.lstat().st_mode),
                      'boot tree name or mode')
                if f.is_symlink():check(item.issym() and item.linkname==os.readlink(f),'boot link mismatch')
                elif f.is_dir():check(item.isdir(),'boot directory mismatch')
                else:check(item.isfile() and hashlib.file_digest(tar.extractfile(item),'sha256').hexdigest()==digest(f),
                           'boot file mismatch')
        output.rename(target)
    return dict(package=package,boot_image=frozen['root_sha256'],entries=len(items),bytes=target.stat().st_size,
                sha256=digest(target),apfs_replay=True,tar_readback=True)

if __name__=='__main__':
    os.umask(0o077)
    if sys.argv[1]=='metal':result=stage()
    elif sys.argv[1]=='trees':result=[tree(t) for t in sys.argv[2:]]
    else:raise SystemExit(2)
    write_json(E/('driver-bundle-'+sys.argv[1]+'.json'),result)
    print(result)
