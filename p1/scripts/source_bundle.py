#!/usr/bin/env python3
"""Version the local P1 source overlay and the recovery-side host programs.
The private archive is designed to be opened beside the pinned ExStorage
workspace and matching private device folder. It never copies user blocks.
"""
import argparse, hashlib, io, json, os, re, tarfile
from pathlib import Path
from snapshot import ROOT, PRIVATE, check
from store_recovery import write_json
from ios_images import digest

def inputs():
    files = [p for p in (ROOT/'p1').rglob('*') if p.is_file() and '__pycache__' not in p.parts and
             p.suffix not in ('.pyc','.pyo') and p.name!='.DS_Store']
    files.extend(ROOT/'evidence'/n for n in ('android-gpt.tsv','android-gpt-checks.json','p1/patch-series.json'))
    for f in sorted(files):
        check(f.resolve()==f and f.stat().st_uid==os.getuid() and f.stat().st_size<8<<20,
              'unexpected project source file')
        yield f.relative_to(ROOT).as_posix(), f

def bundle(label):
    check(re.fullmatch('[a-z0-9-]{1,64}',label),'invalid label')
    parent=PRIVATE/'sources'
    check(PRIVATE.resolve()==PRIVATE and not PRIVATE.stat().st_mode&0o077,'private root')
    parent.mkdir(exist_ok=True,mode=0o700)
    check(parent.resolve()==parent and not parent.stat().st_mode&0o077,'private output')
    path=parent/(label+'.tar')
    check(not path.exists() and not path.with_suffix('.json').exists(),'archive already present')
    files={};total=0
    with path.open('xb') as f:
        with tarfile.open(fileobj=f,mode='w',format=tarfile.PAX_FORMAT) as t:
            for name,src in inputs():
                b=src.read_bytes()
                info=tarfile.TarInfo(name)
                info.mode=0o700 if src.stat().st_mode&0o100 else 0o600
                info.size=len(b)
                t.addfile(info,io.BytesIO(b))
                files[name]=dict(bytes=len(b),sha256=hashlib.sha256(b).hexdigest(),mode=info.mode)
                total+=len(b)
        f.flush();os.fsync(f.fileno())
    with tarfile.open(path,'r:') as t:
        check(t.getnames()==list(files),'source archive order or names')
        for member in t:
            ref=files[member.name]
            check(member.isfile() and member.size==ref['bytes'] and member.mode==ref['mode'] and
                  hashlib.file_digest(t.extractfile(member),'sha256').hexdigest()==ref['sha256'] and
                  ref['sha256']==digest(ROOT/member.name),'source archive readback '+member.name)
    doc=dict(label=label,sha256=digest(path),files=files,checked=True)
    write_json(path.with_suffix('.json'),doc)
    report=dict(label=label,member_count=len(files),source_bytes=total,archive_sha256=doc['sha256'],
                all_members_verified=True,contains_private_geometry=True,contains_partition_images=False)
    write_json(ROOT/'evidence/p1'/('source-bundle-'+label+'.json'),report)
    print(json.dumps(report,indent=2))
if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('label')
    bundle(ap.parse_args().label)
