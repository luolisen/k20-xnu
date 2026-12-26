#!/usr/bin/env python3
"""Add only verified vendor files to a separate, reproducible radio system volume."""
import os,json,hashlib,re,struct,shutil,sys,subprocess
from pathlib import Path
from snapshot import PRIVATE,ROOT,check
from board import P,parse,ranges
from ios_images import digest
S=P/'src/raphael'
C=Path('/Volumes/K20P1Build/build')
def plan():
    f=json.loads((ROOT/'evidence/p1/board-facts.json').read_text())
    check(f['ro.boot.hwc']=='CN' and f['ro.boot.hwversion']=='4.9.2','unknown board')
    pre=PRIVATE/'pre-p1'
    check(digest(pre/'live.dtb')==json.loads((pre/'snapshot.json').read_text())['files']['live.dtb']['sha256'],'unexpected device tree')
    tree=parse((pre/'live.dtb').read_bytes())
    [(lo,hi)]=ranges(tree['/reserved-memory/modem_region']['reg'])
    code=(S/'kernel/bsd/dev/hakios.wifi.c').read_text()
    check(f'WPSS_MEMORY = {lo:#x}u; WPSS_MEMORY_SIZE = 0x{hi-lo:08x}u;' in code,'MPSS memory contract')
    radio=P/'private/vendor'
    manifest=json.loads((radio/'manifest.json').read_text())
    def source(name):
        p=radio/name; v=manifest[name]
        check(p.is_file() and p.resolve()==p and v['sha256']==digest(p) and v['size']==p.stat().st_size,'firmware changed '+name)
        return p
    files=[source('radio/'+x) for x in ['modem.mdt','wlanmdsp.mbn','bd_f11cn.bin']]
    m=files[0].read_bytes()
    check(m[:6]==b'\x7fELF\x01\x01' and struct.unpack_from('<I',m,28)[0]==52,'unexpected MDT')
    phlen,n=struct.unpack_from('<HH',m,42)
    check(phlen==32 and 3<=n<=64 and 52+32*n<=len(m)<=16384,'segment table')
    spans=[];hash_sizes=[]
    for i in range(n):
        typ,off,va,pa,sz,mem,flags,alignment=struct.unpack_from('<8I',m,52+i*32)
        if flags>>24&7==2:hash_sizes.append(sz);continue
        if typ!=1 or not mem:continue
        check(lo<=pa<pa+mem<=hi and sz<=mem,'segment outside MPSS reservation')
        check(all(pa>=b or pa+mem<=a for a,b in spans),'overlapping MPSS segments')
        spans.append((pa,pa+mem))
        if sz:
            p=source('radio/modem.b%02d'%i)
            check(p.stat().st_size==sz,'segment length')
            files.append(p)
    check(min(a for a,b in spans)==lo and hash_sizes==[len(m)-52-n*32],'MDT hash segment')
    for name in sorted(manifest):
        if re.fullmatch(r'ipa/ipa_(?:fws|uc)[.](?:mdt|b[0-9][0-9])',name):files.append(source(name))
    ath=P/'private/ath10k/firmware-5.bin'
    check(digest(ath)=='fef6539e0127579536bc977be57a90d018b83f2931fedc3a8870fbe38d6c4127' and ath.read_bytes().startswith(b'QCA-ATH10K'),'ath10k package')
    files.append(ath)
    print('verified modem segments',len(spans),'in DT reservation',hex(lo),hex(hi),'firmware files',len(files),flush=True)
    return files
def build():
    files=plan()
    src=C/'userland/sysroot';dst=C/'userland/sysroot-radio'
    check(src.is_dir() and not src.is_symlink() and not dst.is_symlink(),'bad source tree')
    if dst.exists():
        from tempfile import mkdtemp
        dst.rename(Path(mkdtemp(prefix='.prior-radio-',dir=dst.parent))/'sysroot-radio')
    subprocess.run(['cp','-al',src,dst],check=True)
    for f in files:
        p=dst/'fw'/f.name
        check(not p.exists() and not p.is_symlink() and p.parent.resolve()==p.parent,'unexpected firmware entry')
        shutil.copyfile(f,p);p.chmod(0o644)
        check(digest(p)==digest(f),'copy changed')
    check(not list((dst/'fw').glob('nv-*')),'private NV may not be in the vendor volume')
    dest=P/'out/ios/system-radio.apfs'
    tmp=dest.with_suffix('.apfs.new')
    subprocess.run([sys.executable,S/'tools/apfs/mkapfs.py','-z','--plain','fw','--time','1797700000','-o',tmp,'System='+str(dst)+',manifest='+str(C/'sysimage/p1.manifest')],check=True)
    tmp.replace(dest)
    subprocess.run([sys.executable,Path(__file__).with_name('verify-apfs.py'),'system-radio'],check=True)
if __name__=='__main__':build()
