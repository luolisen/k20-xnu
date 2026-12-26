#!/usr/bin/env python3
"""Copy only vendor-distributed firmware files from the identified phone, with independent readback."""
from pathlib import Path
import hashlib,os,re,json,struct,collections
from snapshot import check,identity,PRIVATE,adb,adbtext
from board import P
# No EFS, persist, IMEI, pairing state, MAC addresses, network profiles, calibration or /data.
RULES={
  '/vendor/firmware':{'gpu':r'a630_sqe\.fw|a640_gmu\.bin|a640_zap\.(mdt|elf|b\d\d)',
                      'ipa':r'ipa_(fws|uc)\.(elf|mdt|b\d\d)',
                      'audio':r'aw882xx_acf\.bin','haptic':r'aw8697_haptic\.bin'},
  '/vendor/firmware_mnt/image':{'audio':r'adsp\.(mdt|b\d\d)','radio':r'modem\.(mdt|b\d\d)|wlanmdsp\.mbn|bdwlan\.[a-z0-9]{2,5}|bd_[a-z0-9]+\.bin|bdf_[a-z0-9]+\.bin|(?:adsp|modem)[a-z]*\.jsn'},
  '/vendor/bt_firmware/image':{'bt':r'crbtfw\d{2}\.tlv|crnv\d{2}\.(bin|b[0-9a-f]{2})'},
  '/vendor/lib64/camera':{'camera':r'com\.qti\.(sensormodule|tuned)\.raphael_[a-z0-9_]+\.bin'},
}
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def main():
    os.umask(0o077)
    check(identity()==(PRIVATE/'pre-p1/.target').read_text(),'wrong Android handset')
    dest=P/'private/vendor'
    dest.mkdir(mode=0o700,parents=True,exist_ok=True)
    check(dest.resolve()==dest and not dest.stat().st_mode&0o077,'vendor cache must be private')
    files={};totals=collections.Counter()
    for directory,groups in RULES.items():
        entries=adbtext('ls -1 '+directory).splitlines()
        for name in sorted(set(entries)):
            for group,expr in groups.items():
                if not re.fullmatch(expr,name):continue
                remote=directory+'/'+name
                check(adbtext('readlink -f '+remote)==remote,'unexpected link for '+name)
                local=dest/group/name
                local.parent.mkdir(mode=0o700,exist_ok=True)
                check(not local.is_symlink() and local.resolve()==local,'unsafe destination')
                checksum=adbtext('sha256sum '+remote).split()[0]
                if not local.exists():
                    data=adb('cat '+remote,timeout=150)
                    check(hashlib.sha256(data).hexdigest()==checksum and data,'source mismatch: '+name)
                    with local.open('xb') as fd:fd.write(data);fd.flush();os.fsync(fd.fileno())
                check(digest(local)==checksum,'device firmware changed: '+name)
                files[group+'/'+name]={'source':remote,'size':local.stat().st_size,'sha256':checksum}
                totals[group]+=local.stat().st_size
        print('verified',directory,len(files),'cumulative files',flush=True)
    check(identity()==(PRIVATE/'pre-p1/.target').read_text(),'target changed')
    for key in ['gpu/a640_gmu.bin','gpu/a630_sqe.fw','gpu/a640_zap.mdt','gpu/a640_zap.b02','radio/modem.mdt','radio/wlanmdsp.mbn','audio/adsp.mdt']:
        check(key in files,'missing '+key)
    (dest/'manifest.json').write_text(json.dumps(files,indent=2)+'\n')
    print('Verified',len(files),'vendor files. Bytes by group:',dict(totals))
if __name__=='__main__':main()
