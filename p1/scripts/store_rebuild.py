"""Offline reproducibility check for a fixed Raphael boot package.

Recompute the geometry, activation, loader and boot. The existing kernel,
UEFI firmware and two APFS images are inputs, never copied from the phone.
All device-specific bytes are kept in a disposable private directory.
"""
import argparse, json, os, subprocess, sys, tempfile
from pathlib import Path
import store_package as package
from ios_images import digest
from snapshot import ROOT, check
from store_layout import STORE
from store_slot import create_slot
from store_recovery import write_json
from pack_ram import S

def check_artifact(root, name, expected):
    p = root/name
    check(p.is_file() and p.resolve() == p and p.stat().st_nlink == 1 and
          not (p.stat().st_mode & 0o077) and p.stat().st_uid == os.getuid(),
          'unsafe reconstructed file '+name)
    check(p.stat().st_size == expected['bytes'] and digest(p) == expected['sha256'],
          'rebuild differs for '+name)
    return p.stat().st_size

def rebuild(run):
    base, meta = package.verify(run)
    record = meta['record']
    system, root, kernel = (base/x for x in ('system-radio.apfs','root-store.apfs','kernel.macho'))
    cmd = package.bootargs(root, **package.camera_options(meta))
    check(cmd+'\n' == (base/'args.txt').read_text(), 'boot profile or RTC calibration changed')
    with tempfile.TemporaryDirectory(prefix='.rebuild-', dir=STORE) as tmp:
        out = Path(tmp).resolve()
        check(out.parent == STORE and not (out.stat().st_mode & 0o077), 'rebuild must stay private')
        recomputed = create_slot(out, system, root, kernel, cmd, record['slot'],
                                record['generation'], bytes.fromhex(record['store_id']))
        check(recomputed == record, 'activation mismatch')
        (out/'args.txt').write_text(cmd+'\n')
        (out/'p1auto').write_bytes(b'1\0')
        package.loader(out)
        package.check_loader(out)
        subprocess.run([sys.executable, S/'xnuloader/mkpayload.py', '-o', 'embedded.xnup',
                        'loader.efi=loader.efi', 'p1auto=p1auto', 'p1map=slot.map',
                        'kernel='+str(kernel), 'ramdisk='+str(root), '--cmdline',cmd,'--usb'],
                       cwd=out, check=True, stdout=subprocess.DEVNULL)
        package.assemble_boot(out, meta['mode'], (out/'embedded.xnup').read_bytes())
        inputs = {p.name for p in (system, root, kernel)}
        files = set(meta['files']) - inputs
        check({p.name for p in out.iterdir()} == files, 'unexpected rebuild output')
        sizes = {n:check_artifact(out,n,meta['files'][n]) for n in sorted(files)}
        check(all(digest(p) == meta['files'][p.name]['sha256'] for p in (system, root, kernel)),
              'immutable image input changed during build')
        report = dict(package=run,slot=record['slot'],generation=record['generation'],
                      fixed_inputs=sorted(inputs)+['BootShim.bin','SILICIUM_UEFI.fd','raphael.dtb','ramdisk',
                                                   'device binding','RTC calibration'],
                      matched_bytes=sizes,sha256_equal=True,loader_recompiled=True,
                      kernel_recompiled=False,device_access=False)
    write_json(ROOT/f'evidence/p1/store-rebuild-{run}.json',report)
    print(run, len(sizes), 'regenerated files match, including loader, XNUP and padded boot')
    return report

if __name__ == '__main__':
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('package',nargs='+')
    for value in p.parse_args().package:
        rebuild(value)
