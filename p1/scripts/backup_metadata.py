#!/usr/bin/env python3
"""Independent metadata recovery copy. Never touch the original snapshot set."""
import csv,fcntl,json,os,subprocess
from datetime import datetime,timezone
from snapshot import PRIVATE,ROOT,identity,adb,adbtext,check,save
from lab_volume import ensure_private
import ram,gpt

def main():
    ensure_private()
    lock=(PRIVATE/'ram.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    ram.android_preflight()
    check(len(gpt.capture())==6,'GPT mismatch')
    with (ROOT/'evidence/android-gpt.tsv').open() as f:
        row,=[r for r in csv.DictReader(f,delimiter='\t') if r['partition_name']=='metadata']
    node=row['linux_node'];size=int(row['size_bytes'])
    check(node=='sda19' and row['android_by_name_geometry_and_name']=='match' and size==16<<20,'metadata binding')
    dev='/dev/block/'+node
    check(adbtext('readlink -f /dev/block/by-name/metadata')==dev and
          int(adbtext('cat /sys/class/block/'+node+'/size'))*512==size and
          int(adbtext('cat /sys/class/block/'+node+'/start'))*512==int(row['start_lba'])*int(row['logical_block_bytes']),'metadata alias or LBA')
    root=PRIVATE/'metadata';root.mkdir(mode=0o700,exist_ok=True)
    check(root.resolve()==root and root.stat().st_uid==os.getuid() and not root.stat().st_mode&0o077,'private directory')
    now=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out=root/now;out.mkdir(mode=0o700)
    get=lambda:adbtext('sha256sum '+dev).split()[0]
    sig=get(); block=adb('cat '+dev)
    check(get()==sig and identity()==(ram.PRE/'.target').read_text(),'changed while reading')
    rec=save(out,'metadata.img',block,size,sig)
    (out/'manifest.json').write_text(json.dumps(dict(**rec,run=now,source=(ram.PRE/'.target').read_text()),indent=2)+'\n')
    (ROOT/f'evidence/p1/metadata-{now}.json').write_text(json.dumps(dict(run=now,bytes=size,readback_match=True,
        before_after_phone_hash_match=True,source_mode='Android online, independent recovery copy',gpt_luns=6),indent=2)+'\n')
    print('Separate metadata recovery copy verified',now)
if __name__=='__main__':main()
