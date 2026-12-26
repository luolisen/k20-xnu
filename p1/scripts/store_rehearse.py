#!/usr/bin/env python3
"""Only fastboot boot an inactive local package on the pre-install Android.
The production binary must stop before launching a kernel on a missing ticket.
No stage, erase, flash, or filesystem write request is issued here.
"""
import argparse,fcntl,json,re,time
from datetime import datetime,timezone
from pathlib import Path
import gpt,ram,rescue,store_package
from snapshot import PRIVATE,ROOT,check,adb
from recovery_archive import geometry
from store_layout import board_layout,BLK
from store_slot import activation
from ios_images import digest

def main(package):
    lock=(PRIVATE/'ram.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    out,rec=store_package.verify(package);layout=board_layout()
    rescue.android_guard();check(len(gpt.capture())==6,'GPT')
    head=adb('dd if=/dev/block/by-name/userdata bs=4096 count=2 2>/dev/null')
    geometry(head,layout.size)
    off,n=activation(layout,rec['record']['slot'])
    raw=head if off==0 else adb('dd if=/dev/block/by-name/userdata bs=4096 skip=%d count=2 2>/dev/null'%(off//BLK))
    check(len(raw)==n and raw!=(out/'activation.bin').read_bytes() and b'K20STO01' not in raw,'already activated or ambiguous')
    run=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    d=PRIVATE/'runs'/run;d.mkdir(mode=0o700)
    image=out/'boot.img';ram.log('rehearsal',run,'package',package,'verified Android F2FS, slot inactive')
    check(digest(image)==rec['files']['boot.img']['sha256'],'changed image')
    stock=ram.stock_for_boot()
    check('OKAY' in ram.fb(stock,'boot',image,timeout=70),'boot rejected')
    time.sleep(1.5)
    serial=ram.wait_type('xnuloader',140)
    check(serial=='xnuloader','different loader')
    status=ram.var(serial,'result',40)
    rawlog=ram.fetch(serial,d/'binding.log',True)
    (d/'result.txt').write_text(status+'\n')
    ram.log('local loader result',status[:80])
    check(not status.startswith('running'),'unexpected running kernel, no forced reset')
    try:
        import store_live
        token_ok=ram.var(serial,'p1-package')==store_live.identity(out)
        check(token_ok,'different local package')
        match=re.search(rb'P1 store: exact userdata media, slot=(\d+) blocks=(\d+) caching=(\d+) alignment=(\d+)',rawlog)
        check(status.startswith('not-started') and b'P1 local: bound system slot' in rawlog and match and
              int(match[1])==rec['record']['slot'] and int(match[2])==layout.sectors and
              b'P1 store: activation absent or invalid, no writes' in rawlog and
              b'P1 store: local binding rejected before kernel start' in rawlog and
              all(txt not in rawlog for txt in (b'P1 UFS: system verified',b'P1 store: dedicated HFSX mailbox',
                  b'P1 store: reads=',b'Darwin Kernel Version',b'panic(cpu')),'negative test failed; inspect private binding log')
        ram.log('expected local binding rejection, no system, no XNU, no write target')
    finally:
        ram.back()
    rescue.android_guard()
    check(adb('dd if=/dev/block/by-name/userdata bs=4096 count=2 2>/dev/null')==head,'changed Android superblocks')
    check(len(gpt.capture())==6,'post-run GPT')
    report=dict(package=package,run=run,slot=int(match[1]),sectors=int(match[2]),firmware_write_cache=int(match[3]),
                alignment=int(match[4]),usb_boot_only=True,package_id_verified=token_ok,media_binding=True,unmarked_boot_refused=True,
                firmware_write_target_published=False,android_boot_recovery_and_superblocks_unchanged=True,verified_gpt_luns=6)
    (ROOT/f'evidence/p1/store-rehearsal-{run}.json').write_text(json.dumps(report,indent=2)+'\n')
    (out/'rehearsal.json').write_text(json.dumps(dict(**report,boot_sha256=digest(image),package_sha256=digest(out/'package.json')),indent=2)+'\n')
    ram.log('unmarked-device rehearsal PASS',run)
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('package')
    main(ap.parse_args().package)
