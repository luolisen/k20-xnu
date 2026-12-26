"""Immutable, readback-verified inputs common to QEMU and the phone."""
import hashlib,json,os,struct,subprocess,sys
from pathlib import Path
from snapshot import check
from pack_ram import P,S,unpack_xnup
D=P/'out/ios'
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def verified(name):
    rec=json.loads((D/(name+'.verified.json')).read_text())
    path=D/(name+'.apfs')
    check(rec['image']==path.name and path.is_file() and not path.is_symlink(),'invalid APFS path')
    check(path.stat().st_size==rec['bytes'] and rec['sha256']==digest(path),'image changed '+name)
    check(rec['differences']==0 and rec['apfsck']=='clean' and rec['xnu_census']>0,'image not verified')
    with path.open('rb') as f:
        magic,bs,count=struct.unpack_from('<4sIQ',f.read(64),32)
        check(magic==b'NXSB' and bs==4096 and count*bs==rec['bytes'],'APFS geometry')
    return path
def make_payload(dest,small,args,system=None,cache=None,lab=None,*,kernel=None):
    import bootline
    bootline.require(args)
    if kernel is None:kernel=S/'build/artifacts/kernel.macho'
    check(kernel.read_bytes()[:8]==bytes.fromhex('cffaedfe0c000001'),'arm64 kernel required')
    cmd=[sys.executable,S/'xnuloader/mkpayload.py','-o',dest,'kernel='+str(kernel),'ramdisk='+str(small),'--cmdline',args]
    if cache:
        check(not system and cache.is_file() and not cache.is_symlink(),'invalid local map')
        cmd.insert(6,'p1map='+str(cache))
    if lab:
        check(cache and lab.is_file() and not lab.is_symlink() and 'p1_md=1' in args.split(),'missing local system or lab opt-in')
        cmd.insert(6,'p1lab='+str(lab))
    if system:cmd+=['--rdres',format(system.stat().st_size,'x')]
    subprocess.run(cmd,check=True)
    contents=unpack_xnup(dest.read_bytes())
    check(contents['cmdline']==args.encode()+b'\0','command line')
    check(contents['kernel']==kernel.read_bytes() and contents['ramdisk']==small.read_bytes(),'payload mismatch')
    if lab:check(contents['p1lab']==lab.read_bytes(),'data map changed')
    if cache:check(contents['p1map']==cache.read_bytes(),'map changed')
    check(dest.stat().st_size<=0x3f00000,'payload too large')
    return dest
