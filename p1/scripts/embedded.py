#!/usr/bin/env python3
"""Test a one-image local-system boot. Device-specific FIEMAP is ephemeral. Never flash this file."""
import argparse,fcntl,gzip,json,os,subprocess,sys,tempfile,time
from pathlib import Path
from datetime import datetime,timezone
import ram
from snapshot import PRIVATE,check
from pack_ram import S,M,xf,sha,align,unpack_xnup,inputs,verify_boot
from ios_images import make_payload,verified
from local_cache import map_image

def package(dest,mode,system,root,cache,cmdline):
    check(dest.resolve()==dest and dest.is_relative_to(PRIVATE/'runs'),'private build location required')
    check('ufs_write=0' in cmdline.split() and 'loader_return_after=' not in cmdline,'need read-only interactive profile')
    shim,fd,dtb,rd=inputs(mode)
    loader=S/'build/artifacts/loader.efi'; code=loader.read_bytes();xf(code)
    check(b'P1 auto: embedded kernel and root' in code,'embedded boot unsupported')
    src=make_payload(dest/'ios.xnup',root,cmdline,cache=cache)
    want=unpack_xnup(src.read_bytes())
    want.update({'p1auto':b'1\0','usb':b'1\0','loader.efi':code})
    xn=dest/'embedded.xnup';flag=dest/'p1auto'
    flag.write_bytes(b'1\0')
    subprocess.run([sys.executable,S/'xnuloader/mkpayload.py','-o',xn,f'loader.efi={loader}',f'p1auto={flag}',
                    f'p1map={cache}','kernel='+str(S/'build/artifacts/kernel.macho'),f'ramdisk={root}',
                    '--cmdline',cmdline,'--usb'],check=True,stdout=subprocess.DEVNULL)
    data=xn.read_bytes()
    check(unpack_xnup(data)==want and len(data)<=0x3f00000,'embedded XNUP mismatch or too large')
    raw=shim+fd+data
    out=dest/'ephemeral-boot.img'
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        kernel=Path(tmp)/'kernel.gz-dtb'
        kernel.write_bytes(gzip.compress(raw.ljust(align(len(raw),16),b'\0'),compresslevel=4,mtime=0)+dtb)
        subprocess.run([sys.executable,M/'Resources/Scripts/mkbootimg.py','--kernel',kernel,'--ramdisk',M/'Resources/ramdisk',
                        '--header_version','1','--board','HACKiOS','-o',out],check=True)
    boot=out.read_bytes();verify_boot(boot,shim,fd,dtb,data,rd)
    check(len(boot)<=(PRIVATE/'pre-p1/boot.img').stat().st_size,'larger than stock boot')
    rec=dict(kind='fastboot boot only; contains a one-use physical file map',mode=mode,bytes=len(boot),
             boot_sha256=sha(boot),system_sha256=json.loads(system.with_suffix('.verified.json').read_text())['sha256'],
             payload_sha256=sha(data),loader_sha256=sha(code))
    (dest/'embedded.json').write_text(json.dumps(rec,indent=2)+'\n')
    return out,rec

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--mode',choices=('DEBUG','RELEASE'),default='DEBUG')
    a=ap.parse_args()
    os.umask(0o077)
    lock=(PRIVATE/'ram.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    dest=PRIVATE/'runs'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    dest.mkdir(parents=True)
    ram.log('run',dest.name,'ios',a.mode,'embedded')
    system,root=verified('system-radio'),verified('root-device')
    ram.android_preflight()
    cache=map_image(system,dest/'local.map')
    args=ram.ios_args(0,7,root,'panel',False,9,5,3,False,True,3,0,True,2)
    image,rec=package(dest,a.mode,system,root,cache,args)
    # Final file mapping check before leaving Android. Never reuse an old FIEMAP.
    check(map_image(system,dest/'rechecked.map').read_bytes()==cache.read_bytes(),'file moved during packaging')
    stock=ram.stock_for_boot()
    check(sha(image.read_bytes())==rec['boot_sha256'],'image changed after check')
    ram.log('RAM boot',rec['boot_sha256'],'embedded bytes',rec['bytes'])
    (dest/'interactive-start').write_text(str(time.time())+'\n')
    try:
        check('OKAY' in ram.fb(stock,'boot',image,timeout=55),'fastboot did not acknowledge boot')
        ram.log('embedded image sent; waiting for the phone to start XNU without host stage/run')
        time.sleep(1)
        serial=ram.wait_type('xnuloader',145)
        check(serial=='xnuloader','unexpected loader')
        status=ram.var(serial,'result',100)
        raw=ram.fetch(serial,dest/'loader.log',True)
        ram.log('embedded loader result',status)
        if status.startswith('not-started'):
            (dest/'interactive-returned').touch()
        check(status.startswith('running') and b'platform raphael' in raw and b'P1 auto: embedded kernel and root' in raw
              and b'P1 UFS: system verified' in raw and args.encode() in raw,'embedded path failed, inspect private log')
        ram.log('confirmed automatic kernel start, local APFS validated; no host payload or run command')
        elapsed=time.time()-float((dest/'interactive-start').read_text())
        result,raw=ram.monitor_payload(serial,dest,0,6,elapsed=elapsed)
        ram.ios_result(dest,0,result,raw)
    finally:ram.finish_console(dest)
if __name__=='__main__':main()
