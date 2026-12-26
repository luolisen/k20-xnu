"""Raphael installation, A/B update, selection and offline Android restore.
No 'flash', erase, GPT edits, arbitrary destination or live filesystem writes.
A power loss must never cause an unverified conversion to start Android.
"""
import argparse,json,os,re,subprocess,time
from pathlib import Path
from snapshot import ROOT,PRIVATE,check
from ios_images import digest
from ram import log,PRE
import ram,rescue,store_live as live,store_package as pkg,store_transfer as tx,store_freeze as freeze
import recovery_archive as arc,store_recovery as media
from store_layout import board_layout,STORE,BLK,DATA
from store_slot import activation

def load(path):
    check(path.is_file() and path.resolve()==path and path.stat().st_uid==os.getuid() and
          not path.stat().st_mode&0o077,'unsafe state '+path.name)
    return json.loads(path.read_text())
def verify_pair(old,new,upgrade=True):
    a=old['record'];b=new['record']
    check(a['slot'] in (0,1) and b['slot']==1-a['slot'] and
          a['store_id']==b['store_id'] and a['partition_sectors']==b['partition_sectors'] and
          a['sector_count']==b['sector_count'] and a['generation']!=b['generation'],'incompatible slots')
    if upgrade:
        check(new['parent']==old['run'] and b['generation']==a['generation']+1,'not an immediate upgrade')
def reuse_proof(previous,child,inactive):
    """An inactive slot may be reused only with its original verified system."""
    verify_pair(previous,child)
    verify_pair(previous,inactive,False)
    a=inactive['record'];b=child['record']
    check(inactive['run']!=child['run'] and a['generation']<b['generation'] and
          all(a[k]==b[k] for k in ('slot','system_sector','system_length','system_sha256','crc32')) and
          inactive['source']==previous['source']==child['source'],'alternate system differs')
    return dict(package=inactive['run'],slot=a['slot'],system_sha256=a['system_sha256'],system_bytes=a['system_length'])

def update_plan(action,jobs):
    check(action in ('update','select','refresh') and [j.name for j in jobs]==['system','record','boot'],
          'unexpected operation or seed write')
    n={'update':0,'refresh':1,'select':2}[action]
    return jobs[:n],jobs[n:]
def install_ready(package,update):
    base,meta=pkg.verify(package)
    other,second=pkg.verify(update)
    check(meta['record']['slot']==0 and meta['record']['generation']==1 and not meta['parent'],'initial package required')
    verify_pair(meta,second)
    trial=load(base/'rehearsal.json')
    check(trial['package']==package and trial['boot_sha256']==digest(base/'boot.img') and
          trial['package_sha256']==digest(base/'package.json') and trial.get('package_id_verified') and
          trial['unmarked_boot_refused'] and trial['verified_gpt_luns']==6 and
          not trial['firmware_write_target_published'] and trial['android_boot_recovery_and_superblocks_unchanged'],
          'boot image requires a successful unmarked-device test')
    probe=load(base/'probe.json')
    check(probe['package']==package and probe['compiled_read_only'] and not probe['device_writes'] and
          probe.get('usb_eof_verified') and probe.get('tmpfs_only_upload') and
          probe.get('tmpfs_roundtrip_bytes')==meta['files']['boot.padded']['bytes'] and
          probe['original_boot_usb_sha256_match'] and probe['calibration_and_metadata_unchanged'] and
          probe['package_sha256']==digest(base/'package.json') and probe['writer_sha256']==digest(ROOT/'p1/src/store-transfer.c') and
          probe['transport_sha256']==digest(ROOT/'p1/scripts/store_transfer.py'),'recovery receiver probe required')
    for root in (base,other):
        token=live.identity(root).encode()
        check(token in (root/'loader.efi').read_bytes() and b'getvar:p1-package' in (root/'loader.efi').read_bytes(),'store monitor binding')
    return tx.install_order(tx.package_jobs(base,meta,True))

def session_state(package,rollback):
    rec=load(arc.ARCHIVE/rollback/'frozen.json')
    check(rec['rollback']==rollback and rec['manifest']==digest(arc.ARCHIVE/rollback/'manifest.json') and
          rec['audit']==digest(arc.ARCHIVE/rollback/'audit.json'),'invalid final archive')
    base,m=pkg.verify(package,full=False);anchor,first=pkg.verify(rec['package'],full=False)
    check(m['record']['store_id']==first['record']['store_id'] and m['source']==first['source']==(PRE/'.target').read_text(),'unrelated installation')
    return rec

def finish(d,txn,action,package,archive,protected,guards=None,untouched=None):
    media.same_recovery()
    check(sum(rescue.check_gpt())==100 and media.backup_protected()==protected,'GPT, NV or recovery resources changed')
    check(arc.shell('sha256sum /dev/block/sda28',90).split()[0]==digest(PRE/'recovery.img'),'recovery changed')
    if guards is not None:check(media.guards()==guards,'guard regions changed')
    if action!='restore':
        meta=media.active_record(package)
        actual=media.headers()
        check(not untouched or untouched==actual,'HFSX headers changed during update')
        expected=meta['files']['boot.padded']['sha256']
    else:
        expected=digest(PRE/'boot.img')
    check(arc.shell('sha256sum '+media.BOOT,90).split()[0]==expected,'boot readback changed')
    txn.finish()
    public=dict(operation=d.name,action=action,package=package,rollback=archive,verified_gpt_luns=6,
                protected_partitions_match=len(protected),recovery_unchanged=True,boot_sha256_verified=True,
                writes=[dict(kind=j.name,bytes=j.size,slot=j.slot) for j in txn.jobs],
                aggregate_readback_bytes=sum(j.size for j in txn.jobs),complete=True,
                hfsx_headers_valid=action!='restore',restored_f2fs_checked=action=='restore',
                hfsx_headers_preserved=bool(untouched),slot_guards_checked=guards is not None)
    media.write_json(ROOT/f'evidence/p1/store-{action}-{d.name}.json',public)
    media.write_json(STORE/'last-completed.json',dict(**public,source=(PRE/'.target').read_text()))
    log(action,'readbacks and protections passed, operation',d.name)
def launch(package,previous=None):
    media.same_recovery()
    check(arc.shell('sha256sum '+media.BOOT,90).split()[0]==media.active_record(package)['files']['boot.padded']['sha256'],'unexpected boot')
    media.headers()
    ram.run(['adb','-d','reboot'],15);time.sleep(4)
    return live.observe(package,'installed-boot',previous)
def install(package,update):
    jobs=install_ready(package,update)
    d=media.make_transaction()
    log('preparing installation',d.name,'A',package,'B',update)
    fs,main=media.prepare_android(d)
    geo=board_layout()
    before=media.guards()
    for slot in (0,1):
        off,n=activation(geo,slot)
        data=media.read_blocks(off//BLK,n//BLK)
        check(b'K20STO01' not in data,'installation already present')
    archive,protected=freeze.freeze(d,package,update,fs,main)
    # All tools are built, copied, hash-checked and opened read-only first.
    rescue_programs=media.programs(tx.rollback_jobs(archive),d/'rescue')
    prepared=media.programs(jobs,d/'install')
    rescue_programs[1].verify()
    check(before==media.guards() and media.read_blocks(0,2)==(d/'superblocks.bin').read_bytes(),'partitions changed since freeze')
    check(load(arc.ARCHIVE/archive/'frozen.json')['recovery_id']==arc.shell('cat /proc/sys/kernel/random/boot_id'),'recovery changed')
    freeze.verify_replay(package,archive,update)
    check(install_ready(package,update)==jobs,'changed pending installation')
    txn=media.Journal(d,'install',package,archive,jobs,baseline=dict(protected=protected,guards=before,upgrade=update))
    log('final recovery set',archive,'writing pre-tested boot, then slot and seed, activation last')
    for tool in prepared:
        tool.apply(txn)
        check(media.guards()==before,'changed boundary')
        if tool.job.name=='seed':
            media.headers()
            check(media.read_blocks(0,2)==(d/'superblocks.bin').read_bytes(),'activation area changed early')
    finish(d,txn,'install',package,archive,protected,before)
    return launch(package,0)
def enter_installed(package):
    if not ram.devices():
        check(ram.from_phone(ram.run(['adb','-d','get-serialno'],5)) and rescue.sh('getprop ro.twrp.version').startswith('3.7.1'),
              'enter recovery with the stock bootloader or stop the mounted iOS session first')
    else:live.maintenance(package)
    media.prepare_installed(package)
def update_or_select(action,package,other,archive,reuse=None):
    session_state(package,archive)
    current,prior=pkg.verify(package)
    nxt,child=pkg.verify(other)
    verify_pair(prior,child,action!='select')
    check((action=='refresh')==(reuse is not None),'refresh requires the existing inactive package')
    reused=reuse_proof(prior,child,pkg.verify(reuse,False)[1]) if reuse else None
    readers,jobs=update_plan(action,tx.package_jobs(nxt,child))
    check(live.identity(nxt).encode() in (nxt/'loader.efi').read_bytes(),'missing secondary identity')
    d=media.make_transaction()
    enter_installed(package)
    media.active_record(package);headers=media.headers()
    before=media.guards();protected=media.backup_protected()
    frozen=load(arc.ARCHIVE/archive/'protected/verification.json')
    check(frozen['source']==(PRE/'.target').read_text() and protected==frozen['hashes'] and
          set(protected)==set(media.PROTECTED),'protected partitions differ from the installation snapshot')
    baseline=dict(protected=protected,guards=before,headers=headers)
    if readers:
        expected=reuse or other
        media.active_record(expected)
        for tool in media.programs(readers,d/'verify-alt',readonly=True):tool.verify()
        media.active_record(expected);media.active_record(package)
        check(media.headers()==headers and media.guards()==before,'changed while verifying alternate slot')
        if reused:baseline['reused_system']=reused
    tools=media.programs(jobs,d/'target')
    txn=media.Journal(d,action,other,archive,jobs,package,baseline=baseline)
    for tool in tools:
        if tool.job.name=='boot':
            media.active_record(package);media.active_record(other)
            check(media.headers()==headers and media.guards()==before,'active data changed before switch')
        tool.apply(txn)
    finish(d,txn,action,other,archive,protected,before,headers)
    return launch(other)
def check_restored(d,archive):
    check(media.read_blocks(0,2)==(arc.ARCHIVE/archive/'superblocks.bin').read_bytes(),'restored F2FS headers')
    cmd=arc.linux('fsck.f2fs')+f' --dry-run --no-kernel-check -f {arc.DATA}'
    status=arc.shell(f'({cmd}) >{arc.TMP}/restored.log 2>&1; echo $?',600)
    raw=rescue.query('cat '+arc.TMP+'/restored.log',100)
    (d/'restored.log').write_bytes(raw)
    check(status=='0' and raw.count(b'[Ok..]')>=8 and b'SIT valid block bitmap checking' in raw and
          b'valid_block_count matching with CP' in raw and not re.search(rb'\[(Fail|FIX|ASSERT|ERROR)',raw,re.I),'restore failed fsck')
def restore(package,archive):
    session_state(package,archive)
    jobs=tx.rollback_jobs(archive)
    d=media.make_transaction()
    enter_installed(package)
    protected=media.backup_protected()
    check(protected['metadata']==load(arc.ARCHIVE/archive/'protected/verification.json')['hashes']['metadata'],
          'Android metadata changed since final freeze; saved copies retained for inspection')
    tools=media.programs(jobs,d/'restore')
    txn=media.Journal(d,'restore',package,archive,jobs,baseline=dict(protected=protected))
    tools[0].apply(txn)
    check_restored(d,archive)
    tools[1].apply(txn)
    finish(d,txn,'restore',package,archive,protected)
    media.android_return()
    log('Android, root ADB and all GPT pairs returned')
def main():
    ap=argparse.ArgumentParser()
    sub=ap.add_subparsers(dest='action',required=True)
    for op in ('plan','install','update','select','refresh','restore'):
        p=sub.add_parser(op);p.add_argument('package')
        if op!='restore':p.add_argument('other')
        if op in ('update','select','refresh','restore'):p.add_argument('archive')
        if op=='refresh':p.add_argument('--reuse',required=True,help='current package on the inactive slot')
    a=ap.parse_args();lock=media.scoped()
    for field in ('package','other','archive','reuse'):
        if hasattr(a,field):check(re.fullmatch('[0-9]{8}T[0-9]{6}Z',getattr(a,field)),'invalid artifact identifier')
    if a.action=='plan':
        for j in install_ready(a.package,a.other):log(j.target,j.name,j.size,'bytes',len(j.spans),'ranges')
    elif a.action=='install':install(a.package,a.other)
    elif a.action=='restore':restore(a.package,a.archive)
    else:update_or_select(a.action,a.package,a.other,a.archive,getattr(a,'reuse',None))
if __name__=='__main__':main()
