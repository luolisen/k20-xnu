"""Materialize selected comparison sources from pinned P0 Git objects, outside the build."""
import concurrent.futures,hashlib,os,subprocess
from pathlib import Path
from snapshot import ROOT,check
from pack_ram import P
from store_recovery import write_json
OLD=Path('/Volumes/ExStorage/k20-xnu-p0.xV9Fs1kY')
REF=P/'src/board-ref/ports'
V='ports/vayu/ios16-xnu8796/bsd/dev/'
LX='wifi/lx/src/lx_80211.c'
REPOS={
'flame':('NWylynko--ios-flame-main.git','745c4341af86089efb0df851fa8a27fb8face624',
    ['LICENSE']+['phone/wifi/'+x for x in ('ath.c','ath.h','link.c','radio.c','ipnet.c','bridge.c','wland.c','wlfw.c')]),
'vayu':('nomorecoolnicknames--hackios-xnu-kernel-vayu-common.git','e7065ca6017e9cb1a643c8d95393a8e033f8afad',
    ['LICENSES/preferred/MIT','LICENSES/other/APSL-2.0']+[V+'vayu_'+x+'.c' for x in ('wifi_sta','nfc','slpi','ssc','audio','jack','bt')]),
'helium':('HeliumStudio-Dev--hackios-xnu-kernel-raphael-bringup.git','57722468a3774e2ec60017705ec356ae9b31f40e',
    ['LICENSE','LICENSE.APSL',LX,'docs/RAPHAEL-WIFI.md','wifi/lx/ath10k/host.c']),
'op8pro':('dekefake--hackios-op8pro-main.git','8e61187098f2c26c5daee8f9f72b6416aa64b9ab',
    ['LICENSE',LX,'xnu/files/bsd/dev/redwood_mic.c']),
'guacamole':('coreycusick--ios-guacamole-ios27.git','59eafe86a18da2b1a86ca8f127cb1936d3df851e',
    ['LICENSE.txt','xnu/ios27/xnu12377-wifi-assoc540.diff']),
'sm8150':('nomorecoolnicknames--hakios-sm8150-main.git','62c13bc7e2ac48e4a0a2e451d7729e2630297d30',
    ['soc.dtsi','board.dts','README.md']),
'unixnu-raphael':('JohnLeeeeeee678--UniXNU-raphael-main.git','a369063a23e8e30e5a5c3a6035c0d569a3b994cb',
    ['board.toml','patches/0114-sweet-touch-gt9886-normandy.patch'])}

def materialize(key):
    repo,rev,paths=REPOS[key]
    git=['git','-C',str(OLD/repo)]
    def read(*args):return subprocess.check_output(git+list(args),timeout=120)
    check(read('rev-parse',rev+'^{commit}').decode().strip()==rev,'missing pinned commit')
    items={}
    for path in paths:
        mode,kind,oid,name=read('ls-tree',rev,'--',path).decode().strip().split()
        check(mode in ('100644','100755') and kind=='blob' and name==path,'unexpected Git entry')
        dest=REF/key/rev/path
        check(dest.resolve()==dest,'unexpected source path')
        raw=dest.read_bytes() if dest.is_file() else read('cat-file','blob',oid)
        check(hashlib.sha1(b'blob %d\0'%len(raw)+raw).hexdigest()==oid,'wrong source '+path)
        if not dest.exists():
            dest.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
            with dest.open('xb') as f:f.write(raw)
        check(dest.read_bytes()==raw,'source cache write failed')
        items[path]=dict(blob=oid,bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
    return key,dict(repository=repo,commit=rev,files=items)

if __name__=='__main__':
    os.umask(0o077)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        records=dict(pool.map(materialize,REPOS))
    write_json(ROOT/'evidence/p1/port-refs.json',dict(repositories=records,
        scope='Reference only. These objects are separate from the Raphael build inputs.'))
    for key,rec in records.items():print(key,len(rec['files']),sum(f['bytes'] for f in rec['files'].values()))
