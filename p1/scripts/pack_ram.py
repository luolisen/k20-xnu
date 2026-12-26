#!/usr/bin/env python3
"""Pack and independently unpack the identical Android v1 / XNUP format used by the board port."""
from pathlib import Path
import gzip,hashlib,json,os,struct,subprocess,sys,zlib,tempfile
from board import P,M,parse,verify,PRIVATE,check
S=P/'src/raphael'
def sha(b): return hashlib.sha256(b).hexdigest()
def u32(b,n): return struct.unpack_from('<I',b,n)[0]
def align(n,k): return (n+k-1)//k*k
def unpack_xnup(b):
    check(b[:4]==b'XNUP' and len(b)>=32 and u32(b,4)==len(b)-8,'invalid XNUP length')
    p=8; result={}
    while p+24<=len(b):
        tag,n,pad=struct.unpack_from('<16sII',b,p); p+=24
        if tag==bytes(16):
            check(n==pad==0 and p==len(b),'invalid terminator'); return result
        key=tag.split(b'\0')[0].decode('ascii')
        check(b'\0' in tag and key and key not in result and n>0 and not pad and p+align(n,16)<=len(b),'invalid XNUP entry')
        check(not any(b[p+n:p+align(n,16)]),'XNUP padding')
        result[key]=b[p:p+n]; p+=align(n,16)
    raise ValueError('missing XNUP terminator')
def xf(b):
    pe=u32(b,0x3c)
    check(b[:2]==b'MZ' and b[pe:pe+6]==b'PE\0\0\x64\xaa','loader arch')
    check(struct.unpack_from('<H',b,pe+24)[0]==0x20b and struct.unpack_from('<H',b,pe+92)[0]==10,'loader subsystem')
    check(b'P1 RAM: XNUP, no recovery, no block writes' in b,'wrong loader mode')
def verify_boot(image,shim,fd,dtb,payload,rd):
    check(image[:8]==b'ANDROID!' and u32(image,40)==1 and u32(image,1644)==1648,'Android header')
    check(image[48:64].rstrip(b'\0')==b'HACKiOS','image tag')
    page=u32(image,36); ks=u32(image,8); rs=u32(image,16)
    check(page in (2048,4096) and u32(image,24)==0,'page/second stage')
    k=image[page:page+ks]; base=page+align(ks,page)
    check(len(image)==base+align(rs,page) and image[base:base+rs]==rd,'ramdisk')
    h=hashlib.sha1()
    for data in (k,rd,b'',b''): h.update(data);h.update(struct.pack('<I',len(data)))
    check(image[576:596]==h.digest(),'Android v1 ID')
    d=zlib.decompressobj(16+zlib.MAX_WBITS); b=d.decompress(k)+d.flush()
    check(d.eof and d.unused_data==dtb,'appended DTB')
    expected=shim+fd+payload
    check(b==expected.ljust(align(len(expected),16),b'\0'),'BootShim, FD or payload mismatch')
    check(shim[56:60]==b'ARM\x64' and struct.unpack_from('<QQ',shim,8)==(0x9fc00000,len(fd)),'shim FD mapping')
    check(fd[40:44]==b'_FVH' and len(fd)==0x300000,'FD header')
    check(len(payload)<=0x3f00000 and unpack_xnup(payload)['usb']==b'1\0','missing RAM console')
def inputs(mode):
    a=P/'out/uefi'/mode
    dtb=(P/'out/board/raphael.dtb').read_bytes()
    meta=json.loads((P/'out/board/board.json').read_text())
    check(sha(dtb)==meta['sha256'],'board file mismatch')
    verify(parse((PRIVATE/'pre-p1/live.dtb').read_bytes()),parse(dtb))
    hdr=(M/'Silicon/Silicium/SiliciumPkg/Library/BootManagerLib/XnuLoader.h').read_text()
    check('0xF0000000ULL' in hdr and '0x04000000ULL' in hdr,'platform ABI')
    log=(P/f'logs/uefi-{mode}.log').read_text(errors='replace')
    check('- Done -' in log and any('XnuLoader.c' in l and '-DXNU_NO_DISK_LOG' in l and '-DXNU_PAYLOAD_BOOT' in l for l in log.splitlines()),'missing UEFI RAM build flags')
    for h in ['xnuloader/raphael-data-config.h','kernel/bsd/dev/raphael-data-config.h']:
        check('#define RAPHAEL_DATA_ARMED 0' in (S/h).read_text(),'armed data configuration')
    return (a/'BootShim.bin').read_bytes(),(a/'SILICIUM_UEFI.fd').read_bytes(),dtb,(M/'Resources/ramdisk').read_bytes()
def main(mode='DEBUG'):
    check(mode in ('DEBUG','RELEASE'),'unknown target')
    os.umask(0o077)
    dest=P/'out/ram'/mode;dest.mkdir(exist_ok=True,parents=True)
    shim,fd,dtb,rd=inputs(mode)
    loader=S/'build/artifacts/loader.efi'; xf(loader.read_bytes())
    with tempfile.TemporaryDirectory(dir=dest) as t:
        tmp=Path(t); payload=tmp/'xnup.bin'; kernel=tmp/'kernel.gz-dtb'; img=tmp/'boot.img'
        subprocess.run([sys.executable,S/'xnuloader/mkpayload.py','-o',payload,f'loader.efi={loader}','--usb'],check=True)
        xn=payload.read_bytes()
        check(unpack_xnup(xn)=={'loader.efi':loader.read_bytes(),'usb':b'1\0'},'payload mismatch')
        raw=shim+fd+xn
        kernel.write_bytes(gzip.compress(raw.ljust(align(len(raw),16),b'\0'),compresslevel=6,mtime=0)+dtb)
        subprocess.run([sys.executable,M/'Resources/Scripts/mkbootimg.py','--kernel',kernel,'--ramdisk',M/'Resources/ramdisk','--header_version','1','--board','HACKiOS','-o',img],check=True)
        verify_boot(img.read_bytes(),shim,fd,dtb,xn,rd)
        records={k:{'bytes':len(v),'sha256':sha(v)} for k,v in {'boot.img':img.read_bytes(),'xnup.bin':xn,'loader.efi':loader.read_bytes(),'BootShim.bin':shim,'SILICIUM_UEFI.fd':fd,'raphael.dtb':dtb}.items()}
        payload.replace(dest/'xnup.bin'); img.replace(dest/'boot.img')
        (dest/'components.json').write_text(json.dumps(records,indent=2)+'\n')
        print(mode,'verified RAM loader image',records['boot.img'])
if __name__=='__main__': main(*sys.argv[1:])
