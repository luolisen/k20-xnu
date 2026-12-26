#!/usr/bin/env python3
"""Local, read-only capture. All radio, calibration and identifying bytes stay on FileVault."""
import csv, hashlib, json, os, re, subprocess, sys
from pathlib import Path
from datetime import datetime, timezone
ROOT = Path(__file__).resolve().parents[2]
PRIVATE = Path.home() / 'Library' / 'Application Support' / 'K20-XNU' / 'private'
PARTS = 'xbl xblbak xbl_config xbl_configbak boot recovery dtbo vbmeta misc abl ablbak persist persistbak fsg fsc modemst1 modemst2'.split()
def check(test, msg):
    if not test: raise RuntimeError(msg)
def adb(cmd, timeout=100):
    return subprocess.check_output(['adb','-d','exec-out', 'su', '-c', cmd], timeout=timeout)
def adbtext(cmd):
    return adb(cmd).decode().strip()
def identity():
    check(subprocess.check_output(['adb','-d','shell','getprop','ro.product.device']).strip()==b'raphael','device mismatch')
    check(adbtext('id -u')=='0','root unavailable')
    check(adbtext('getprop ro.boot.flash.locked')=='0','check bootloader status')
    return hashlib.sha256(adb('getprop ro.serialno')).hexdigest()
def save(out, name, data, expected, remote):
    digest = hashlib.sha256(data).hexdigest()
    check(len(data)==expected, f'{name}: wrong length {len(data)}')
    check(remote==digest, f'{name}: content mismatch')
    p=out/name
    if p.exists():
        check(p.is_file() and not p.is_symlink() and hashlib.sha256(p.read_bytes()).hexdigest()==digest,f'{name}: existing snapshot differs')
    else:
        with p.open('xb') as fd:
            fd.write(data)
            fd.flush()
            os.fsync(fd.fileno())
    check(hashlib.sha256(p.read_bytes()).hexdigest()==digest,f'{name}: readback failed')
    print(name, len(data), 'readback OK', flush=True)
    return {'bytes':len(data),'sha256':digest}
def main():
    os.umask(0o077)
    check('FileVault is On' in subprocess.check_output(['fdesetup','status'],text=True), 'choose an encrypted destination')
    who = identity()
    out=PRIVATE/'pre-p1'
    out.mkdir(exist_ok=True,parents=True,mode=0o700)
    check(out.resolve()==out and not (out.stat().st_mode & 0o077),'unsafe destination permissions')
    marker=out/'.target'
    if not marker.exists(): marker.write_text(who)
    check(marker.read_text()==who, 'target changed')
    records={}
    with (ROOT/'evidence/android-gpt.tsv').open() as f: rows=list(csv.DictReader(f,delimiter='\t'))
    fdt=adb('cat /sys/firmware/fdt')
    check(fdt[:4]==bytes.fromhex('d00dfeed') and int.from_bytes(fdt[4:8],'big')==len(fdt),'invalid fdt')
    records['live.dtb']=save(out,'live.dtb',fdt,len(fdt),adbtext('sha256sum /sys/firmware/fdt').split()[0])
    for part in PARTS:
        [r]=[row for row in rows if row['partition_name']==part]
        node=r['linux_node']
        check(re.fullmatch('sd[a-f][0-9]+',node) and r['android_by_name_geometry_and_name']=='match','unexpected alias')
        source='/dev/block/by-name/'+part
        check(adbtext('readlink -f '+source)=='/dev/block/'+node,part+' target changed')
        check(int(adbtext('cat /sys/class/block/'+node+'/size'))*512==int(r['size_bytes']),part+' size changed')
        check(int(adbtext('cat /sys/class/block/'+node+'/start'))*512==int(r['start_lba'])*int(r['logical_block_bytes']),part+' start changed')
        data=adb('cat '+source)
        remote=adbtext('sha256sum '+source).split()[0]
        if part=='xbl': check(remote=='2feb056c7224ff5a1ed27fdbfc2e527f05db40b1ac7754684da17d34a821e043','unmatched XBL')
        records[part+'.img']=save(out,part+'.img',data,int(r['size_bytes']),remote)
    check(who==identity(),'target changed')
    doc={'time':datetime.now(timezone.utc).isoformat(),'files':records}
    (out/'snapshot.json').write_text(json.dumps(doc,indent=2)+'\n')
    print('Verified',len(records),'inputs. Hashes and raw bytes retained in private directory only.')
if __name__=='__main__': main()
