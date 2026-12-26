"""Extract exact mac80211 source references, never edit the ath10k work tree."""
from pathlib import Path
import os,subprocess,tempfile
from pack_ram import P,S
from snapshot import check,ROOT
from ios_images import digest
from store_recovery import write_json
TAR=S/'xnu-deps/build/ath10k/cache/linux-7.0.14.tar.xz'
SHA='de9999b784d2293f00d39c62d8f92a08ab8a54bc4e80ffd250a0c09cb07a0f98'
REF=P/'src/board-ref/wifi-7.0.14'
FILES=['net/wireless/core.c','net/wireless/chan.c','net/wireless/reg.c','include/net/cfg80211.h','include/net/mac80211.h']+[
    'net/mac80211/'+k for k in ('link.c','iface.c','cfg.c','chan.c','ht.c','main.c','mlme.c','rx.c','sta_info.c',
                               'tx.c','util.c','vht.c','spectmgmt.c','ieee80211_i.h')]
def read():
    check(TAR.resolve()==TAR and digest(TAR)==SHA,'Linux source archive changed')
    table={}
    with tempfile.TemporaryDirectory(dir=P/'tmp') as tmp:
        subprocess.run(['tar','-xf',TAR,'-C',tmp,'--strip-components','1',*('linux-7.0.14/'+n for n in FILES)],check=True)
        for n in FILES:
            src=Path(tmp)/n;dst=REF/n
            check(src.resolve()==src and src.is_file() and dst.resolve()==dst,'reference path')
            if not dst.exists():
                dst.parent.mkdir(exist_ok=True,parents=True,mode=0o700)
                with dst.open('xb') as f:f.write(src.read_bytes())
            check(digest(dst)==digest(src),'Linux input mismatch '+n)
            table[n]=digest(dst)
    write_json(ROOT/'evidence/p1/wifi-sources.json',dict(archive=TAR.name,sha256=SHA,sources=table))
    print('Linux 7.0.14:',len(table),'verified files')
if __name__=='__main__':
    os.umask(0o077)
    read()
