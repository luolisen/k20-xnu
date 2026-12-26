#!/usr/bin/env python3
"""Rehearse RAM recovery using only the phone's previously verified TWRP.
The bootloader uses 'boot', never 'flash'. In recovery this probe only queries
metadata, reads verified ranges, and requests a normal reboot.
"""
import fcntl,hashlib,json,os,struct,subprocess,time,zlib
from datetime import datetime,timezone
from pathlib import Path
from snapshot import PRIVATE,ROOT,adb,adbtext,check
from gpt import validate
import ram
PRE=ram.PRE

def ramdisk():
    img=PRE/'recovery.img'
    b=img.read_bytes();meta=json.loads((PRE/'snapshot.json').read_text())['files'][img.name]
    check(len(b)==meta['bytes'] and hashlib.sha256(b).hexdigest()==meta['sha256'],'changed recovery')
    check(b[:8]==b'ANDROID!' and struct.unpack_from('<II',b,36)==(4096,1),'wrong boot image')
    ks,rs=struct.unpack_from('<I4xI',b,8);off=4096+((ks+4095)//4096)*4096
    check(off+rs<=len(b) and b[off:off+2]==b'\x1f\x8b','recovery ramdisk')
    raw=zlib.decompress(b[off:off+rs],31);pos=0;files={}
    while raw[pos:pos+6] in (b'070701',b'070702'):
        fields=[int(raw[pos+6+n*8:pos+14+n*8],16) for n in range(13)]
        namelen=fields[11];length=fields[6]
        check(0<namelen<4096 and pos+110+namelen<=len(raw),'cpio name length')
        name=raw[pos+110:pos+110+namelen-1].decode()
        at=(pos+110+namelen+3)&~3
        check(at+length<=len(raw) and name not in files,'cpio bounds')
        if name=='TRAILER!!!':break
        files[name]=raw[at:at+length];pos=(at+length+3)&~3
    check('system/bin/twrp' in files and 'system/bin/adbd' in files and 'system/etc/twrp.flags' in files,'not TWRP')
    check(not any(k.endswith(('openrecoveryscript','recovery/command')) for k in files),'recovery script in ramdisk')
    return img,len(files)

def android_guard():
    ram.android_preflight()
    b=adb('dd if=/dev/block/by-name/misc bs=4096 count=1 2>/dev/null')
    check(len(b)==4096 and b[:32] in (bytes(32),b'bootonce-bootloader'.ljust(32,b'\0')) and not any(b[32:832]),'pending boot request')
    for root in ('/data/cache/recovery','/cache/recovery','/data/recovery'):
        for item in ('command','openrecoveryscript'):
            check(adbtext(f'if test -s {root}/{item}; then echo yes; else echo no; fi')=='no','pending recovery task')
    for n in ('recovery','boot'):
        check(adbtext('sha256sum /dev/block/by-name/'+n,).split()[0]==ram.sha((PRE/(n+'.img')).read_bytes()),'changed '+n)

def query(cmd,timeout=25):
    child=subprocess.run(['adb','-d','exec-out',cmd],capture_output=True,timeout=timeout)
    check(child.returncode==0,'recovery read failed')
    return child.stdout
def sh(cmd,timeout=25):
    return query(cmd,timeout).decode().strip()

def wait_recovery():
    deadline=time.monotonic()+120
    while time.monotonic()<deadline:
        try:
            if ram.devices():
                time.sleep(1);continue
            child=subprocess.run(['adb','-d','get-state'],capture_output=True,timeout=4)
            if child.returncode==0 and child.stdout.strip() in (b'device',b'recovery'):
                mode=sh('getprop ro.bootmode')
                if sh('id -u')=='0' and sh('getprop ro.twrp.version') and sh('test -e /system/bin/twrp && echo yes')=='yes':
                    return mode
                if sh('getprop sys.boot_completed')=='1' and mode!='recovery':
                    raise RuntimeError('normal Android returned')
        except (subprocess.TimeoutExpired,UnicodeDecodeError):pass
        time.sleep(1)
    raise RuntimeError('TWRP USB root not observed')

def check_gpt():
    db=json.loads((ROOT/'evidence/android-gpt-checks.json').read_text())
    check([row['lun'] for row in db]==['sd'+d for d in 'abcdef'],'invalid GPT reference')
    counts=[]
    for row in db:
        disk=row['lun'];n=row['logical_blocks'];first=row['first_usable_lba'];last=row['last_usable_lba']
        check(int(sh('cat /sys/class/block/'+disk+'/size'))*512==n*4096,'capacity mismatch')
        def read(start,count,side):
            cmd=f'dd if=/dev/block/{disk} bs=4096 skip={start} count={count} 2>/dev/null'
            raw=query(cmd)
            check(len(raw)==count*4096 and raw==query(cmd) and raw==(PRE/f'gpt/{disk}-{side}.bin').read_bytes(),'GPT readback '+disk)
            return raw
        a=read(0,first,'head');b=read(last+1,n-last-1,'tail')
        counts.append(len(validate(a,b,row)))
    return counts

def verify_recovery(boot_package=None):
    # Updates and rescue must match a byte-verified known installation.
    # The original Android image remains mandatory for every other caller.
    replacement=None
    if boot_package is not None:
        import store_package
        _,pkg=store_package.verify(boot_package,full=False)
        replacement=pkg['files']['boot.padded']['sha256']
    info=read_recovery_state()
    check(info.pop('observed_boot_sha256')==(replacement or ram.sha((PRE/'boot.img').read_bytes())),'wrong boot')
    info['boot_matches_backup']=not bool(replacement)
    if replacement:info['boot_matches_package']=boot_package
    return info

def read_recovery_state():
    # Inspection only. The normal verifier above requires an exact trusted boot.
    check(sh('id -u')=='0' and sh('getprop ro.twrp.version'),'not root recovery')
    version=sh('getprop ro.twrp.version')
    import re
    v=re.match(r'[0-9]+(?:\.[0-9]+){1,4}',version)
    info={'twrp_version':v[0] if v else 'present','adb_uid':0,'same_usb_identity':ram.from_phone(ram.run(['adb','-d','get-serialno'],5))}
    counts=check_gpt();check(sum(counts)==100,'incomplete LUNs')
    info['gpt_entries']=counts
    for name,node in [('recovery','sda28'),('boot','sde49'),('userdata','sda31')]:
        check(sh('readlink -f /dev/block/bootdevice/by-name/'+name)=='/dev/block/'+node,'wrong by-name target for '+name)
        if name=='recovery':
            check(sh('sha256sum /dev/block/'+node,60).split()[0]==ram.sha((PRE/'recovery.img').read_bytes()),'wrong recovery')
            info['recovery_matches_backup']=True
        if name=='boot':info['observed_boot_sha256']=sh('sha256sum /dev/block/'+node,60).split()[0]
    for a in ('dd','sha256sum','sync','blockdev','make_f2fs','sgdisk','umount'):
        info['tool_'+a]=bool(sh('command -v '+a+' || true'))
    mounts=sh("awk '$2==\"/data\" || $2==\"/cache\" || $2==\"/system\" || $2==\"/tmp\" {print $2,$3}' /proc/mounts").splitlines()
    info['mounts']={v.split()[0]:v.split()[1] for v in mounts if len(v.split())==2}
    info['tmp_filesystem']=sh('stat -f -c %T /tmp')
    info['memory_mib']=int(sh("awk '/^MemAvailable:/ {print $2}' /proc/meminfo"))//1024
    return info

def main():
    os.umask(0o077)
    lock=(PRIVATE/'ram.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    ram.log('checking Android, recovery image and boot requests')
    android_guard();image,entries=ramdisk()
    ram.log('TWRP ramdisk verified, entries',entries)
    stock=ram.stock_for_boot()
    check('OKAY' in ram.fb(stock,'boot',image,timeout=70),'RAM recovery not acknowledged')
    ram.log('temporary recovery image accepted')
    time.sleep(2)
    wait_recovery()
    ram.log('TWRP and root ADB detected')
    sentinel=check_gpt()
    check(sum(sentinel)==100,'unrecognized phone')
    try:
        info=verify_recovery()
        ram.log('TWRP verified both GPTs, boot and recovery. Data mount',info['mounts'].get('/data','absent'))
        info.update(timestamp=datetime.now(timezone.utc).isoformat(),boot_method='stock fastboot boot',ramdisk_entries=entries)
    finally:
        subprocess.run(['adb','-d','reboot'],check=True,timeout=12,capture_output=True)
        time.sleep(3);ram.back()
    info['android_and_su_returned']=True
    (ROOT/'evidence/p1/recovery-rehearsal.json').write_text(json.dumps(info,indent=2)+'\n')
    ram.log('rehearsal complete')
if __name__=='__main__':main()
