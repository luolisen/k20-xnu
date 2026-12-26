"""Stage a verified, non-personal iOS System APFS as an ordinary Android file.

Never opens a block device for writing. System only, no NV or user data. The
F2FS file is never modified through its extents. Map is re-read for every boot.
"""
import os,sys,subprocess,hashlib,struct,time,json,csv,re,zlib
from pathlib import Path
from snapshot import PRIVATE,ROOT,check,identity,adbtext
from ios_images import verified,digest
from pack_ram import P
from gpt import validate
REMOTE='/data/local/k20-xnu-p1'
PRE=PRIVATE/'pre-p1'
def shell(cmd,timeout=60,stdin=None):
    res=subprocess.run(['adb','-d','shell','-T',"su -c '"+cmd+"'"],stdin=stdin or subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout)
    check(res.returncode==0,'Android cache command failed: '+res.stderr.decode(errors='replace')[:150])
    return res.stdout.decode().strip()
def setup():
    check(identity()==(PRE/'.target').read_text(),'unexpected device')
    shell(f'umask 077; if [ ! -e {REMOTE} ]; then mkdir -m 700 {REMOTE}; fi')
    check(shell(f'readlink -f {REMOTE}; stat -c %u:%g:%a:%F {REMOTE}').splitlines()==[REMOTE,'0:0:700:directory'],'cache permissions')
    check(shell('stat -c %d /data/local/k20-xnu-p1')==shell('stat -c %d /data'),'cache volume')
    check(shell('readlink -f /dev/block/bootdevice/by-name/userdata')=='/dev/block/sda31','unexpected userdata alias')
def fname(image):
    check(image.name in ('system.apfs','system-radio.apfs'),'system volume only')
    return REMOTE+'/'+digest(image)+'.apfs'
def stage(name='system-radio'):
    setup()
    image=verified(name)
    remote=fname(image)
    size=image.stat().st_size
    check(size%4096==0 and 0<size<=0xffffffff,'system geometry')
    if shell(f'if [ -e {remote} ]; then echo exists; fi')!='exists':
        tmp=remote+'.'+os.urandom(6).hex()+'.part'
        print('Sending',size,'bytes to a new private Android file',flush=True)
        t=time.monotonic()
        with image.open('rb') as src:
            shell(f'umask 077; set -C; cat > {tmp} && sync',timeout=1400,stdin=src)
        check(shell(f'stat -c %s:%u:%a:%h {tmp}')==f'{size}:0:600:1','received cache attributes')
        check(shell(f'sha256sum {tmp}',timeout=200).split()[0]==Path(remote).stem,'cache checksum')
        shell(f'test ! -e {remote} && mv -n {tmp} {remote} && sync')
        print('Staged and verified in %.1fs'%(time.monotonic()-t),flush=True)
    check(shell(f'test ! -L {remote} && stat -c %s:%u:%a:%h {remote}')==f'{size}:0:600:1','installed cache attributes')
    check(shell(f'sha256sum {remote}',timeout=200).split()[0]==Path(remote).stem,'installed cache checksum')
    print('Verified on Android',image.name,size,flush=True)
    return remote
def install_reader():
    p=P/'out/probes/android-cache-map'
    h=digest(p);remote=REMOTE+'/map-'+h
    if shell(f'if [ -e {remote} ]; then echo exists; fi')!='exists':
        with p.open('rb') as src:shell(f'umask 077; set -C; cat >{remote} && chmod 700 {remote}',stdin=src)
    check(shell(f'test ! -L {remote} && stat -c %u:%a:%h {remote}')=='0:700:1' and
          shell(f'sha256sum {remote}').split()[0]==h,'cache reader changed')
    return remote
MAP_HEADER=struct.Struct('<8sIIQQQ16s16sII')
def bind_geometry():
    g=json.loads((ROOT/'evidence/android-gpt-checks.json').read_text())[0]
    check(g['lun']=='sda' and g['logical_block_bytes']==4096,'userdata LUN')
    path=PRE/'gpt'
    manifest=json.loads((path/'manifest.json').read_text())
    def get(side):
        p=path/f'sda-{side}.bin'
        check(digest(p)==manifest[p.name],'GPT backup changed')
        return p.read_bytes()
    h=get('head');t=get('tail')
    result=validate(h,t,g)
    [(index,name,start,end)]=[row for row in result if row[1]=='userdata']
    check(index==31 and name=='userdata','wrong userdata index')
    base=2*4096+(index-1)*128
    typ,unique=struct.unpack_from('<16s16s',h,base)
    check(typ!=bytes(16) and unique!=bytes(16),'empty partition ID')
    return start,end,typ,unique
def descriptor(geometry,size,crc,extents):
    start,end,typ,unique=geometry
    check(0<start<=end<2**32 and 0<size<2**32 and not size%4096 and 1<=len(extents)<=1024,'cache map bounds')
    blob=MAP_HEADER.pack(b'K20SYS01',1,len(extents),start,end,size,typ,unique,crc,0)
    spans=[];pos=0
    for logical,first,count in extents:
        check(logical==pos and first>0 and count>0 and first+count<=end-start+1 and (pos+count)*4096<=size,'extent bounds')
        check(all(first>=b or first+count<=a for a,b in spans),'duplicate extent')
        spans.append((first,first+count));pos+=count
        blob+=struct.pack('<II',first,count)
    check(pos*4096==size,'extent coverage')
    return blob+struct.pack('<I',zlib.crc32(blob))
def map_image(image,dest,audit=False):
    check(image==P/'out/ios/system-radio.apfs','only the non-personal radio system is staged')
    setup()
    command=install_reader()
    ref=json.loads(image.with_suffix('.verified.json').read_text())
    size=image.stat().st_size
    check(ref['image']==image.name and size==ref['bytes'] and re.fullmatch('[a-f0-9]{64}',ref['sha256']),'image reference')
    remote=REMOTE+'/'+ref['sha256']+'.apfs'
    check(shell(f'test ! -L {remote} && stat -c %s:%u:%a:%h {remote}')==f'{size}:0:600:1','stage system-radio first')
    base=command+' '+ref['sha256']+' '
    raw=shell(base+('audit' if audit else 'map'),timeout=300)
    check(raw==shell(base+'map'),'mapping changed')
    rows=raw.splitlines(); marker=rows.pop().split()
    geo=bind_geometry()
    check(marker==['OK',str((geo[1]-geo[0]+1)*4096),str(size),str(len(rows))],'extent report')
    extents=[tuple(map(int,line.split())) for line in rows]
    crc=0;h=hashlib.sha256()
    with image.open('rb') as f:
        while block:=f.read(4<<20):crc=zlib.crc32(block,crc);h.update(block)
    check(h.hexdigest()==ref['sha256'],'source changed')
    data=descriptor(geo,size,crc,extents)
    check(dest.parent.resolve()==dest.parent and dest.is_relative_to(PRIVATE/'runs'),'private map location')
    with dest.open('xb') as f:f.write(data)
    check(dest.read_bytes()==data,'cache map write')
    print('UFS file preflight',len(extents),'extents',size,'bytes, CRC32 %08x'%crc,flush=True)
    return dest

if __name__=='__main__':stage(*sys.argv[1:])
