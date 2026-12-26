#!/usr/bin/env python3
"""Run a bounded iOS guest with no network, physical disks, USB passthrough or public monitor."""
from pathlib import Path
from datetime import datetime,timezone
import argparse,subprocess,shutil,os,sys,re,time,socket,json,tempfile
from ios_images import verified,make_payload,P,S,digest
from snapshot import check
def snapshot(sockfile,out):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(15);s.connect(str(sockfile));f=s.makefile('rwb')
        check('QMP' in json.loads(f.readline()),'bad monitor handshake')
        for cmd in [{'execute':'qmp_capabilities'},{'execute':'screendump','arguments':{'filename':str(out)}}]:
            f.write(json.dumps(cmd).encode()+b'\r\n');f.flush()
            msg=json.loads(f.readline())
            while 'event' in msg:msg=json.loads(f.readline())
            check('return' in msg,'failed framebuffer capture')
    if out.exists():
        subprocess.run(['sips','-s','format','png',out,'--out',out.with_suffix('.png')],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        out.unlink()
def main():
    os.umask(0o077)
    ap=argparse.ArgumentParser();ap.add_argument('--seconds',default=110,type=int);ap.add_argument('--cpus',default=2,type=int,choices=[1,2,4]);ap.add_argument('--variant',default='gui',choices=['gui','basic','cli'])
    a=ap.parse_args();check(10<=a.seconds<=900,'guest timer')
    sysimg=verified('system');small=verified('root-'+a.variant)
    t=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    root=P/'out/qemu-ios'/t;esp=root/'esp';efi=esp/'EFI/BOOT'
    efi.mkdir(parents=True)
    print('QEMU iOS',root,'TCG',a.cpus,flush=True)
    fw=Path(os.environ.get('QEMU_FIRMWARE','/opt/homebrew/opt/qemu/share/qemu'))
    shutil.copyfile(S/'build/artifacts/loader.efi',efi/'BOOTAA64.EFI')
    shutil.copyfile(fw/'edk2-arm-vars.fd',root/'vars.fd')
    args=f'loader_return_after={a.seconds} epoch={int(time.time())} sb_delay=8 virtio_input=1 cpus={a.cpus} ufs=0 ufs_write=0 modem=0 adsp=0 gpu=0 wifi=0 -v'
    make_payload(root/'payload.bin',small,args,sysimg)
    # Board's loader on QEMU virt chooses 0xf4000000. Verify this again from the live boot log.
    size=7<<30; off=0xfc000000-0x40000000
    check(off+sysimg.stat().st_size+(768<<20)<size,'guest memory')
    with tempfile.TemporaryDirectory(dir=P/'tmp') as tmp:
        tmp=Path(tmp); ram=tmp/'ram.img';sock=tmp/'qmp'
        with ram.open('wb') as f,sysimg.open('rb') as src:
            f.truncate(size);f.seek(off);shutil.copyfileobj(src,f,4<<20)
        cmd=['qemu-system-aarch64','-M','virt,gic-version=3,memory-backend=ram','-cpu','cortex-a76','-smp',str(a.cpus),'-m','7G','-accel','tcg,tb-size=384',
          '-object',f'memory-backend-file,id=ram,size={size},mem-path={ram},share=off',
          '-drive',f'if=pflash,format=raw,readonly=on,file={fw}/edk2-aarch64-code.fd',
          '-drive','if=pflash,format=raw,file=vars.fd','-drive','file=fat:ro:esp,format=raw,if=virtio,readonly=on',
          '-device','loader,file=payload.bin,addr=0xF0000000,force-raw=on','-global','virtio-mmio.force-legacy=false',
          '-device','virtio-tablet-device','-device','virtio-keyboard-device','-device','ramfb','-nic','none','-display','none',
          '-serial','stdio','-monitor','none','-qmp',f'unix:{sock},server=on,wait=off','-no-reboot']
        with (root/'serial.log').open('wb') as log:
            p=subprocess.Popen(cmd,cwd=root,stdout=log,stderr=subprocess.STDOUT)
            start=time.monotonic();next_shot=17
            try:
                while p.poll() is None:
                    elapsed=int(time.monotonic()-start)
                    check(elapsed<a.seconds*3+90,'QEMU timeout')
                    if elapsed>=next_shot:
                        try:snapshot(sock,root/f'screen-{elapsed:04d}.ppm')
                        except Exception as ex:print('frame',type(ex).__name__,flush=True)
                        next_shot=elapsed+25
                    time.sleep(1)
            finally:
                if p.poll() is None:
                    p.terminate()
                    try:p.wait(8)
                    except subprocess.TimeoutExpired:p.kill();p.wait()
        raw=(root/'serial.log').read_bytes()
        print('QEMU exit',p.returncode,'serial bytes',len(raw))
        check(p.returncode==0 and b'phys window f4000000 ' in raw and b'panic(cpu' not in raw and b'loader_return_after expired' in raw,'guest failed to return cleanly')
        check(b'Hello from a dynamically linked program!' in raw,'missing dyld test')
        print('PASS QEMU iOS dynamic process and bounded return')
if __name__=='__main__':main()
