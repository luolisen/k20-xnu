"""Compile NativeAdreno in a separate tree. Keep the current P1 framebuffer."""
import json,os,re,subprocess,hashlib
from pathlib import Path
from snapshot import ROOT,check
from pack_ram import S,P
from ios_images import digest
from store_recovery import write_json
import clean_kernel
V='experiments/metal-apps-v24'
ABI=('iokit/Kernel/hakios.gpu.cpp','iokit/Kernel/NativeAdrenoABI.h',
     'iokit/Kernel/hakios.native-metal.h','bsd/dev/hakios.adreno.c')
FB='iokit/Kernel/MiniIOMobileFramebuffer.cpp'
DEST=P/'out/rebuild/metal-abi-173'
def gitdata(path):
    return subprocess.check_output(['git','-C',S,'show',clean_kernel.BASE+':'+path])
def build():
    check(set(json.loads(gitdata(V+'/kernel-overlay.json')))==set(ABI)|{FB,'iokit/Kernel/minifb-compose.h'},'V24 contents')
    series,_=clean_kernel.tree(DEST,173)
    kern=DEST/'kernel';fb=digest(kern/FB)
    check(fb==digest(S/'kernel'/FB),'P1 framebuffer mismatch')
    delta={}
    for f in ABI:
        dst=kern/f
        if dst.exists():check(dst.read_bytes()==gitdata('kernel/'+f),'would overwrite P1 changes')
        raw=gitdata(V+'/kernel-overlay/'+f)
        check(raw==(S/V/'kernel-overlay'/f).read_bytes(),'edited overlay')
        dst.write_bytes(raw)
        delta[f]=digest(dst)
    check('RaphaelNativeMetalStart();' in (kern/ABI[0]).read_text() and
          'RaphaelMetal: experimental NativeAdreno ABI enabled' in (kern/ABI[2]).read_text(),'incomplete probe')
    print('Pristine tree ready. V24 GPU user client only, P1 display unchanged.',flush=True)
    env=os.environ.copy()
    env.update(clean_kernel.version_inputs(S/'build/artifacts/kernel.macho'))
    env['JOBS']='7'
    with (P/'logs/metal-abi-173.log').open('xb') as log:
        subprocess.run(['bash','scripts/build-components.sh','kernel'],cwd=DEST,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
    image=DEST/'build/artifacts/kernel.macho'
    check(digest(kern/FB)==fb and b'RaphaelMetal: experimental NativeAdreno ABI enabled' in image.read_bytes(),'missing native service')
    report=dict(base=clean_kernel.BASE,patches=len(series),overlay=delta,framebuffer=fb,
        kernel_sha256=digest(image),bytes=image.stat().st_size,desktop_replaced=False,device_tested=False)
    write_json(ROOT/'evidence/p1/metal-kernel-173.json',report)
    print(report)
if __name__=='__main__':
    os.umask(0o077)
    build()
