"""Restore the omitted 20F66 Spotlight model directories on the boot volume."""
import argparse,hashlib,json,os,plistlib,shutil,stat,subprocess,tempfile
from pathlib import Path
from snapshot import ROOT,check
from pack_ram import P
from ios_images import digest
from store_recovery import write_json
from store_root import U

NAME='SpotlightServices.framework'
REL=Path('System/Library/PrivateFrameworks')/NAME
BASE=U/'sysroot-radio'/REL
SOURCE=U.parent/'sysimage/rootfs.dmg'
ORIGINAL='f384c7452c7253e04a4f22c7312fe2065fdcbe9958ade10876d2e1aae44a497c'
DMG='64354ba3475d3c34d6fc531f75585a7b24af0fdb7a3a8a2bdf95c7f351a3f290'
MODELS={
    'spotlight_l2.mlmodelc/_B0000.DAT':'d61c3ce5e115f6b6f098a3c2d6116fc3e6583a96a05a375c69746a7b32f6c2a3',
    'spotlight_l2.mlmodelc/coremldata.bin':'0b2b0d248881f6d73356e30a6785e3d99c5fe84e568d6ac2f49eb62bf6b04fe1',
    'spotlight_l2_mail.mlmodelc/_B0000.DAT':'3a78834a67ece1257bf1e11f9b870a5d05d87acff32c260e868547f313c3d996',
    'spotlight_l2_mail.mlmodelc/coremldata.bin':'4baa5c23d1ab7081cd2bc4ac228108429d9e29b75661384de5b8b4f9fc6a19c4',
    'spotlight_l2_recency_mail.mlmodelc/_B0000.DAT':'67bff96dc3bd38fbbac3645d1377acb4b3fee7e6f181034daed455f1c3fbd820',
    'spotlight_l2_recency_mail.mlmodelc/coremldata.bin':'d9a43edaedfc7578a6c7cca8f106f411aea8e185e939107f5fef62c41bc0eb32'}
CACHE=P/'out/analysis/20F66/spotlight-resources'

def files(base,staged=False):
    check(base.is_dir() and base.resolve()==base,'missing framework or indirect path')
    entries={}
    for f in [base,*base.rglob('*')]:
        check(not f.is_symlink() and (f.is_file() or f.is_dir()),'unexpected framework member')
        if staged:check(stat.S_IMODE(f.stat().st_mode)==(0o755 if f.is_dir() else 0o644),'unexpected bundle permissions')
        if f.is_file():entries[f.relative_to(base).as_posix()]=digest(f)
    return entries

def original():
    base=files(BASE)
    check(len(base)==23 and hashlib.sha256(json.dumps(base,sort_keys=True).encode()).hexdigest()==ORIGINAL and
          plistlib.loads((BASE/'Info.plist').read_bytes())['CFBundleIdentifier']=='com.apple.SpotlightServices',
          'resident framework changed')
    return base

def extract():
    manifest=json.loads((ROOT/'evidence/p1/ipsw.json').read_bytes())
    member=manifest['members']['rootfs.dmg']
    check(manifest['build']=='20F66' and SOURCE.resolve()==SOURCE and SOURCE.stat().st_size==member['size']
          and member['member']=='096-04088-077.dmg' and digest(SOURCE)==member['sha256']==DMG,'different iOS source')
    check(CACHE.parent.resolve()==CACHE.parent and not os.path.lexists(CACHE),'existing or indirect model cache')
    with tempfile.TemporaryDirectory(dir=CACHE.parent,prefix='.model-') as tmp:
        path=Path(tmp)
        targets=[str(REL/f) for f in MODELS]
        subprocess.run(['7z','x','-y',str(SOURCE),*targets],cwd=path,check=True,stdout=subprocess.DEVNULL)
        check(files(path/REL)==MODELS,'model extraction differs')
        (path/REL).rename(CACHE)
    report=dict(build='20F66',system_member=member['member'],system_sha256=DMG,model_files=files(CACHE),
                resident_files=len(original()),model_bytes=sum((CACHE/f).stat().st_size for f in MODELS))
    write_json(ROOT/'evidence/p1/spotlight-resources-20F66.json',report)
    print('verified',len(MODELS),'original model files',report['model_bytes'])

def validate(tree):
    base=tree/NAME
    check(files(base,True)=={**original(),**MODELS},'incomplete or changed SpotlightServices resources')
    check({p.relative_to(base).as_posix() for p in base.rglob('*') if p.is_dir()}==
          {'assets_334','_CodeSignature',*(str(Path(name).parent) for name in MODELS)},'unexpected directories')

def stage(tree):
    check(tree in (U/'root-perf',U/'root-store') and tree.resolve()==tree and
          tree.is_dir() and not os.path.lexists(tree/NAME),'unexpected staging directory')
    source=original()
    if not CACHE.exists():extract()
    check(files(CACHE)==MODELS,'different cached models')
    with tempfile.TemporaryDirectory(dir=tree.parent,prefix='.spotlight-stage-') as tmp:
        base=Path(tmp)/NAME
        for folder,items in [(BASE,source),(CACHE,MODELS)]:
            for key in items:
                out=base/key
                out.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(folder/key,out)
                out.chmod(0o644)
        for d in [base,*base.rglob('*')]:
            if d.is_dir():d.chmod(0o755)
        validate(Path(tmp))
        base.rename(tree/NAME)
    validate(tree)
    print('SpotlightServices resources',len(source),'retained plus',len(MODELS),'from IPSW')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--stage',type=Path)
    args=p.parse_args()
    if args.stage:stage(args.stage.absolute())
    elif CACHE.exists():check(files(CACHE)==MODELS and original(),'cached resources differ')
    else:extract()
