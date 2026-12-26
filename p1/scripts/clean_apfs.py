#!/usr/bin/env python3
"""Repack the initial local iOS images from the case-sensitive filesystem trees.
This test does not alter the active image set, make a phone connection or reuse
the generated APFS containers as build inputs.
"""
import argparse,hashlib,json,os,runpy,subprocess,sys,tempfile
from pathlib import Path
from snapshot import ROOT,check
from pack_ram import P,S
from ios_images import digest
import store_package as pkg
from store_root import tree_for
from store_recovery import write_json
C=Path('/Volumes/K20P1Build/build')
def rebuild(package):
    base,meta=pkg.verify(package,False)
    manifest=C/'sysimage/p1.manifest'
    program=S/'tools/apfs/mkapfs.py'
    check(manifest.is_file() and manifest.resolve()==manifest and program.resolve()==program,'unsafe build path')
    record=dict(package=package,manifest_sha256=digest(manifest),generator_sha256=digest(program),
        input='assembled case-sensitive userland trees including existing binaries and firmware',
        ipsw_reextracted=False,inputs_recompiled=False,device_access=False,images={})
    for name,tree,desc,timestamp in [
            ('root-store.apfs','root-store','redwood=',1683900000),
            ('system-radio.apfs','sysroot-radio','System=',1797700000)]:
        source=tree_for(meta) if name=='root-store.apfs' else C/'userland'/tree
        check(source.resolve()==source and source.is_dir(),'unsafe image tree')
        check(not any((source/'fw').glob('nv-*')) and not (source/'fw/network').exists(),'private data in image')
        recipe=desc+str(source)
        if name=='system-radio.apfs':
            plan=runpy.run_path(str(ROOT/'p1/scripts/radio-system.py'))['plan']()
            for f in plan:check(digest(f)==digest(source/'fw'/f.name),'different radio file')
            recipe+=',manifest='+str(manifest)
        else:
            from store_camera import validate
            record['camera_components']=validate(source,tuned=bool(pkg.camera_options(meta)))
        with tempfile.TemporaryDirectory(prefix='apfs-',dir=P/'out/rebuild') as wd:
            # mkapfs seeds container and volume UUIDs from basename(output).
            # radio-system.py publishes through a .new file, diag-image.sh does not.
            generator_name=name+'.new' if name=='system-radio.apfs' else name
            out=Path(wd)/generator_name
            with (base/name).open('rb') as f: container_id=f.read(88)[72:88]
            check(hashlib.sha256((generator_name+'container').encode()).digest()[:16]==container_id,
                  'container UUID seed differs from the original packaging recipe')
            subprocess.run([sys.executable,program,'-z','--plain','fw','--time',str(timestamp),
                            '-o',out,recipe],check=True)
            reference=meta['files'][name]
            built=digest(out)
            check(digest(base/name)==reference['sha256'] and out.stat().st_size==reference['bytes'] and
                  built==reference['sha256'],'nonidentical APFS output for '+name)
            record['images'][name]=dict(bytes=out.stat().st_size,sha256=built,byte_identical=True,time=timestamp,
                                       generator_basename=generator_name)
            print('byte-identical',name,out.stat().st_size,flush=True)
    check(digest(program)==record['generator_sha256'] and digest(manifest)==record['manifest_sha256'],'inputs changed')
    write_json(ROOT/f'evidence/p1/clean-apfs-{package}.json',record)
    return record
if __name__=='__main__':
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('package')
    rebuild(p.parse_args().package)
