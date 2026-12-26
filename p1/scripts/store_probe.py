"""Inspect UFS read-only. Exercise the real USB upload and EOF in tmpfs."""
import argparse,secrets,subprocess
from snapshot import ROOT,check
from ios_images import digest
from store_recovery import (scoped,make_transaction,prepare_android,programs,read_blocks,
    same_recovery,guards,android_return,write_json,board_layout,backup_protected,PRE,log)
import store_transfer as tx,store_package as pkg,rescue,recovery_archive as arc

def tmpfs_loopback(job,d):
    """Build a regular-file-only Android receiver, with no block-device path."""
    check(job.name=='boot' and job.spans==((0,job.capacity),) and job.size<=256<<20,
          'expected a single padded boot stream')
    job.validate()
    folder=d/'loopback'
    folder.mkdir(mode=0o700)
    header=folder/'transfer-config.h'
    header.write_text('#define OP 5\n#define SLOT 0\n#define SYSTEM_SIZE 0\n'
        f'#define CAPACITY {job.size}ULL\n#define BOOT_SIZE CAPACITY\n#define DATA_SIZE 0\n'
        'static const struct span runs[]={{0,CAPACITY}};\n')
    exe=folder/'file-only'
    cc=(tx.P/'tools/bin/ld.lld').resolve().parent/'aarch64-linux-android28-clang'
    subprocess.run([cc,'-std=c11','-DP1_FILE_TEST=1','-O2','-static','-Wall','-Wextra','-Werror',
        '-I',folder,ROOT/'p1/src/store-transfer.c','-o',exe],check=True)
    code=exe.read_bytes()
    check(code.startswith(b'\x7fELF\x02\x01') and b'/dev/block/' not in code,'unexpected file receiver')
    return exe

def try_upload(job,d):
    exe=tmpfs_loopback(job,d)
    same_recovery()
    tag='loop-'+secrets.token_hex(8)
    arc.push(exe,tag,'700')
    binary=arc.TMP+'/'+tag
    tmp=binary+'.tmp'
    check(arc.shell('stat -f -c %T '+arc.TMP)=='tmpfs' and arc.shell('readlink -f '+arc.TMP)==arc.TMP,
          'tmpfs required')
    arc.shell(f'umask 077; set -C; dd if=/dev/zero bs=4096 count={job.size//4096} 2>/dev/null > {tmp}')
    check(arc.shell(f'stat -f -c %T {tmp}')=='tmpfs' and arc.shell(f'stat -c %s:%a:%h {tmp}')==f'{job.size}:600:1'
          and arc.shell('readlink -f '+tmp)==tmp,'unsafe tmpfs file')
    def cmd(op):return ['adb','-d','shell','-T',f'{binary} {op} {tmp}']
    try:
        tx.send(cmd('apply'),job.blocks(),job.sha256,job.size,timeout=150)
        check(arc.shell('sha256sum '+tmp).split()[0]==job.sha256,'tmpfs digest mismatch')
        tx.verify_bytes(cmd('verify'),job.sha256,job.size)
        same_recovery()
        log('USB binary stream, EOF and independent tmpfs SHA-256 PASS',job.size)
        return job.size
    finally:
        same_recovery()
        arc.shell('rm -f '+tmp+' '+binary)

def probe(package,rollback):
    lock=scoped()
    base,meta=pkg.verify(package)
    initial=tx.package_jobs(base,meta,True)
    original=tx.rollback_jobs(rollback)
    d=make_transaction()
    log('read-only recovery transfer probe',d.name)
    prepare_android(d)
    try:
        protected=backup_protected()
        marks=guards()
        check((d/'superblocks.bin').read_bytes()==read_blocks(0,2),'superblocks changed')
        inspect=programs(initial,d/'installed',True)
        log('system, seed, activation and boot boundary inspection passed')
        rescue_tools=programs(original,d/'rescue',True)
        rescue_tools[1].verify()
        log('archived Android restore range boundaries passed')
        transferred=try_upload(initial[-1],d)
        check(marks==guards() and protected==backup_protected(),'unexpected UFS changes')
        check(sum(rescue.check_gpt())==100,'after-probe GPT mismatch')
        same_recovery()
        check((d/'superblocks.bin').read_bytes()==read_blocks(0,2),'unexpected F2FS header change')
        info=dict(run=d.name,package=package,rollback=rollback,compiled_read_only=True,device_writes=False,
                  tmpfs_roundtrip_bytes=transferred,tmpfs_only_upload=True,usb_eof_verified=True,
                  installed_ranges=[len(p.job.spans) for p in inspect],restore_ranges=len(original[0].spans),
                  original_boot_usb_sha256_match=True,calibration_and_metadata_unchanged=True,
                  gpt_luns=6,slot_guards_and_footer=True,f2fs_superblocks_unchanged=True)
    finally:android_return()
    info['android_returned']=True
    write_json(ROOT/f'evidence/p1/store-probe-{d.name}.json',info)
    write_json(base/'probe.json',dict(**info,package_sha256=digest(base/'package.json'),
               writer_sha256=digest(ROOT/'p1/src/store-transfer.c'),transport_sha256=digest(ROOT/'p1/scripts/store_transfer.py')))
    log('recovery probe passed',d.name)
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('package');ap.add_argument('rollback')
    a=ap.parse_args()
    probe(a.package,a.rollback)
