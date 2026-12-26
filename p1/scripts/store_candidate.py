"""Test an exact store kernel and boot volume against a disposable HFSX in RAM.
Use the current immutable slot as the System input. No phone storage writes
during this test. Normal local iOS resumes with its own /var after shutdown.
"""
import argparse,hashlib,json,os,re,secrets,shutil,struct,zlib
from pathlib import Path
from snapshot import PRIVATE,ROOT,check
from pack_ram import S,sha,xf,unpack_xnup
from store_layout import board_layout,BLK,MIB,private
from ios_images import digest,verified,make_payload
from store_recovery import scoped,stamp,write_json
import store_package as pkg,store_dev,store_live,offline_file,ram,lab_volume as lab,shadow_volume as sh
import settings_inputs

SEED='7ded6822e62e94e53edd5cefb6a33bce6317cbb72ee4ded61e597a6a6c2415c3'
HEADER=struct.Struct('<8sII')
def read(path):return json.loads(path.read_text())
def check_dir(d):
    check(d.parent==PRIVATE/'runs' and re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',d.name) and d.resolve()==d and
          d.is_dir() and d.stat().st_uid==os.getuid() and not d.stat().st_mode&0o077,'unsafe trial directory')
def safe(p):
    check(p.is_file() and p.resolve()==p and p.stat().st_nlink==1 and p.stat().st_uid==os.getuid() and
          not p.stat().st_mode&0o077,'unsafe input '+p.name)
    return p
def args_for(root,*,rear_warmup=None,handset_av=False,motion=False,sense=False):
    cmd=pkg.bootargs(root,rear_warmup=rear_warmup,handset_av=handset_av,motion=motion,sense=sense)
    check(cmd.count('p1_md=0 p1_bus=3')==1,'unexpected production mode')
    args=cmd.replace('p1_md=0 p1_bus=3','p1_md=1 p1_gen=0 p1_bus=2 p1_inline=1')
    import bootline
    bootline.require(args)
    return args
def profile(args,root,*,rear_warmup=None,handset_av=False,motion=False,sense=False):
    fields=args.split();keys=[t.split('=',1)[0] for t in fields]
    check(args==args_for(root,rear_warmup=rear_warmup,handset_av=handset_av,motion=motion,sense=sense) and root.name=='root-store.apfs' and len(keys)==len(set(keys)) and
          {'ufs_write=0','ufs=2','p1_rmtfs=1','p1_md=1','p1_gen=0','p1_bus=2','p1_inline=1',
           'p1_sectors='+str(board_layout().sectors),'var_hfs=ufs_darwin_data','modem=0','ipa_preboot=2'}<=set(fields)
          and not any(v.startswith(('p1_cut','p1_wan','ufs_native','loader_return','p1_gsi','cam_front','rd=')) for v in fields),
          'profile differs from isolated store candidate')
    check((('p1_slpi=12' if sense else 'p1_slpi=11') in fields)==motion and ('p1_slpi' in keys)==motion,'unexpected motion mode')
    if handset_av:
        check({'p1_av=2','p1_slim=10','cam_warmup=4','wifi_file=0','wifi=1'}<=set(fields) and
              not set(keys).intersection(('p1_join','mic','p1_camdiag','touch_lat','p1_ui_guard','wifi_loud',
                'p1_nfc','rec_secs','p1_retract','p1_cycle','p1_from_top','cam_hall')),'unexpected joint media mode')
def compact(raw,key):
    check(re.fullmatch(rb'[a-f0-9]{32}',key) and sh.SKIP+2*BLK<=len(raw)<=sh.SKIP+4096*BLK and
          len(raw)%BLK==0,'invalid ticket or sparse length')
    return HEADER.pack(b'K20INL01',len(raw),zlib.crc32(raw))+raw+key
def seed_raw(full=False):
    p=sh.verify(0);l=board_layout()
    check(digest(p)==SEED,'unexpected initial HFSX image')
    with p.open('rb') as src:
        rows=sh.indices(src,l.sectors)
        check(2<=len(rows)<=4096 and list(rows)==sorted(rows),'unordered HFSX seed')
        size=sh.SKIP+len(rows)*BLK;src.seek(0);raw=src.read(size)
        check(len(raw)==size,'short HFSX seed')
    if full:check(sh.materialize(p,l)==len(rows),'empty HFSX validation')
    return raw
def manifest(d):
    check_dir(d)
    info=read(safe(d/'from-store.json'))
    check(info['data']=='inline-shadow' and re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',info['operation']),'candidate type')
    base,meta=pkg.verify(info['package'],False)
    r=meta['record']
    check(info['slot']==r['slot'] and info['crc']==r['crc32'] and info['system_bytes']==r['system_length'] and
          safe(d/'local.map').read_bytes()==(base/'slot.map').read_bytes(),'candidate System map')
    check(read(safe(d/'lab.json'))==dict(generation=0,parent=SEED,shadow=True,inline=True,sectors=board_layout().sectors)
          and safe(d/'use-var').stat().st_size==0,'candidate volume metadata')
    return info,r
def verify_payload(d,root,system):
    info,r=manifest(d)
    opts=pkg.camera_options(info)
    args=args_for(root,**opts);profile(args,root,**opts)
    carrier=safe(d/'lab.map').read_bytes()
    check(carrier==compact(seed_raw(),carrier[-32:]),'sparse seed changed')
    kernel=safe(d/'kernel.macho')
    data=safe(d/'ios.xnup').read_bytes()
    check(len(data)<=0x3f00000 and unpack_xnup(data)==dict(cmdline=args.encode()+b'\0',p1lab=carrier,
          p1map=(d/'local.map').read_bytes(),ramdisk=root.read_bytes(),kernel=kernel.read_bytes()),'candidate XNUP mismatch')
    check(digest(system)==r['system_sha256'] and system.stat().st_size==r['system_length'],'unverified System image')
    code=safe(d/'loader.efi').read_bytes();xf(code)
    check(b'P1 lab: inline HFSX seed' in code and b'P1 store: sparse RAM mailbox' in code and
          b'P1 local: bound system slot' not in code and b'P1 store: dedicated HFSX mailbox' not in code,
          'RAM loader isolation failed')
    return dict(trial=d.name,package=info['package'],operation=info['operation'],slot=info['slot'],
            kernel_sha256=digest(kernel),system_sha256=r['system_sha256'],root_sha256=digest(root),
            boot_sha256=digest(safe(d/'boot.img')),loader_sha256=sha(code),payload_sha256=sha(data),
            seed_sha256=SEED,seed_pages=(len(carrier)-48-sh.SKIP)//BLK,sectors=board_layout().sectors,**opts)
def frozen_kernel(stamp,package,state,root,system,opts):
    """Reuse the preflight kernel only. The test gets a fresh carrier and ticket."""
    check(re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',stamp or ''),'invalid preflight ID')
    original=PRIVATE/'runs'/stamp
    check_dir(original)
    check(not any(os.path.lexists(original/p) for p in ('interactive','installed-package',
          'interactive-returned','loader.log','kernel.log','results.json','returned-store.json')),
          'expected an offline preflight')
    rec=verify_payload(original,root,system)
    check(read(safe(original/'candidate.json'))==rec and rec['package']==package and
          rec['operation']==state['operation'] and pkg.camera_options(rec)==opts,'different candidate inputs')
    return safe(original/'kernel.macho')

def prepare(package,d,*,rear_warmup=None,handset_av=False,motion=False,sense=False,kernel_from=None,graphics_base=False):
    check_dir(d);check(not list(d.iterdir()),'fresh candidate directory required')
    state=store_dev.last(package)
    base,meta=pkg.verify(package)
    r=meta['record'];root=verified('root-store');system=verified('system-radio')
    opts=pkg.camera_request(rear_warmup,handset_av,motion,sense)
    if graphics_base:
        import store_graphics
        check(not kernel_from,'conflicting candidate inputs')
        kernel=store_graphics.kernel(package,opts,root,system)
    else:
        kernel=(frozen_kernel(kernel_from,package,state,root,system,opts) if kernel_from
                else S/'build/artifacts/kernel.macho')
    from store_root import U,matches_image
    from store_camera import validate,DEFAULTS,verify_av_inputs
    check(os.path.lexists(U/'root-store'/DEFAULTS)==handset_av,'camera image and requested profile differ')
    import store_motion
    check(store_motion.selected(U/'root-store')==motion,'motion image and requested profile differ')
    import store_sense
    check(store_sense.selected(U/'root-store')==sense,'ambient image and requested profile differ')
    if motion:store_motion.verify_inputs(U/'root-store',kernel)
    if opts:
        files=validate(U/'root-store')
        check((DEFAULTS in files)==handset_av,'camera inputs and profile differ')
        if handset_av:verify_av_inputs(files,kernel)
        check(matches_image(U/'root-store',root),'candidate volume differs from camera source tree')
    cmd=args_for(root,**opts);profile(cmd,root,**opts)
    boot=ram.trusted_boot('DEBUG')
    for src in (boot,S/'build/artifacts/loader.efi',kernel,base/'slot.map'):
        dst=d/('local.map' if src.name=='slot.map' else src.name)
        shutil.copyfile(src,dst);check(digest(safe(dst))==digest(src),'copy failed '+src.name)
    raw=seed_raw(True)
    (d/'lab.map').write_bytes(compact(raw,secrets.token_hex(16).encode()))
    write_json(d/'lab.json',dict(generation=0,parent=SEED,shadow=True,inline=True,sectors=board_layout().sectors))
    (d/'use-var').touch(exist_ok=False)
    write_json(d/'from-store.json',dict(package=package,operation=state['operation'],slot=r['slot'],
         crc=r['crc32'],system_bytes=r['system_length'],data='inline-shadow',**opts))
    make_payload(d/'ios.xnup',root,cmd,cache=d/'local.map',lab=d/'lab.map',kernel=d/'kernel.macho')
    rec=verify_payload(d,root,system)
    check(rec['boot_sha256']==digest(ram.trusted_boot('DEBUG')) and rec['loader_sha256']==digest(S/'build/artifacts/loader.efi'),
          'RAM loader changed')
    write_json(d/'candidate.json',rec)
    ram.log('verified isolated payload',d.name,'seed pages',rec['seed_pages'],'sectors',rec['sectors'])
    return rec
def collect(serial,d,raw):
    info,r=manifest(d)
    rec=read(safe(d/'candidate.json'))
    carrier=safe(d/'lab.map').read_bytes();key=carrier[-32:]
    check(serial=='xnuloader' and carrier==compact(seed_raw(),key) and rec['seed_sha256']==SEED and
          rec['package']==info['package'] and rec['payload_sha256']==digest(safe(d/'ios.xnup')),'wrong inline experiment')
    check(pkg.camera_options(info)==pkg.camera_options(rec),'camera candidate option mismatch')
    source=b'\n'.join(x.read_bytes() for x in d.glob('live-*.log'))+b'\n'+raw
    marker=('P1 lab: inline HFSX seed pages=%d RAM-only, no carrier'%rec['seed_pages']).encode()
    matches=re.findall(rb'P1 lab: returned HFSX bytes=(\d+) crc=([0-9a-f]+)\b',raw)
    check(marker in source and b'P1 store: sparse RAM mailbox' in source and b'P1 store: dedicated HFSX mailbox' not in source and
          b'panic(cpu' not in source and len(matches)==1 and int(matches[0][0])==lab.SIZE and
          ('P1 UFS: system verified bytes=%d extents=1 crc=%x '%(r['system_length'],r['crc32'])).encode() in source,
          'unverified inline return')
    tmp=d/'usb-inline.tmp';dst=d/'inline.pack'
    check(not any(x.exists() or x.is_symlink() for x in (tmp,dst,d/'readback.json')),'existing inline result')
    ram.fb(serial,'oem','p1data',key.decode('ascii'),timeout=12)
    ram.fb(serial,'get_staged',tmp,timeout=240)
    check(safe(tmp).stat().st_size==lab.SIZE,'USB byte count')
    crc=0;h=hashlib.sha256()
    with tmp.open('rb') as f,dst.open('xb') as out:
        while block:=f.read(4*MIB):
            crc=zlib.crc32(block,crc);h.update(block)
            if block==bytes(len(block)):out.seek(len(block),1)
            else:check(out.write(block)==len(block),'short candidate copy')
        check(out.tell()==lab.SIZE,'short candidate stream')
        out.truncate(lab.SIZE);out.flush();os.fsync(out.fileno())
    check(crc==int(matches[0][1],16) and h.hexdigest()==digest(dst)!=SEED,'candidate CRC or sparse copy')
    pages=sh.materialize(dst,board_layout(),inline_run=d)
    check(pages>rec['seed_pages'],'no data pages written')
    write_json(d/'readback.json',dict(sha256=h.hexdigest(),crc32=crc,bytes=lab.SIZE,pages=pages,fsck=True))
    tmp.unlink()
    (d/'lab-received').write_text('1\n')
    ram.log('HFSX readback PASS generation 1 logical sectors',rec['sectors'],'pages',pages,'CRC and fsck OK')
def evidence(d,root,system,*,fsck=False):
    rec=verify_payload(d,root,system)
    check(read(safe(d/'candidate.json'))==rec,'candidate manifest changed')
    out=read(safe(d/'readback.json'));packed=safe(d/'inline.pack')
    check(out['sha256']==digest(packed)!=SEED and out['fsck'] and out['bytes']==packed.stat().st_size==lab.SIZE and
          out['pages']>rec['seed_pages'] and safe(d/'lab-received').read_text()=='1\n','candidate result changed')
    if fsck:check(sh.materialize(packed,board_layout(),inline_run=d)==out['pages'],'candidate HFSX recheck')
    kernel=safe(d/'kernel.log').read_bytes()
    import bootline
    line=bootline.observed(args_for(root,**pkg.camera_options(rec)),kernel)
    text=b'\n'.join(safe(p).read_bytes() for p in sorted(d.glob('*.log'))).decode('utf8','replace')
    check(safe(d/'interactive-returned').is_file() and read(safe(d/'results.json'))['result'].startswith('returned') and
          ('P1 lab: inline HFSX seed pages=%d RAM-only, no carrier'%rec['seed_pages']) in text and
          ('P1 lab: returned HFSX bytes=%d crc=%x'%(lab.SIZE,out['crc32'])).encode() in kernel and
          'P1 store: sparse RAM mailbox' in text and 'P1 store: dedicated HFSX mailbox' not in text and
          'P1 lab: md2 mapped' not in text and 'loader_return_after expired' not in text and
          'K20/P1 data PASS var=1 previous=0 next=1 bytes=2097189 fsync=1 remount=0' in text,
          'missing clean isolated shutdown or data pattern')
    if pkg.camera_options(rec):
        check('raphael-camera: preview warmup=4; clean content rejection is retryable' in text and
              'raphael-camera: rear live-read preview registered' in text and
              'raphael-camera: preview warmup=8;' not in text,'rear profile not applied by kernel')
    facts=offline_file.live_info(d)
    facts.pop('loader_bound');facts.pop('clean')
    from store_camera import sidebar_runtime
    sidebar=sidebar_runtime(text)
    if sidebar:
        check(sidebar['guarded'],'sidebar work outside desktop checks')
        facts['sidebar']=sidebar
    if rec.get('handset_av'):
        from store_camera import av_trial_runtime
        facts['av_runtime']=av_trial_runtime(d)
        facts['bootline']=line
    if rec.get('motion'):
        import store_motion
        facts['motion_runtime']=store_motion.runtime(d)
    facts['device_name']=settings_inputs.store_name_evidence(text)
    returned=read(safe(d/'returned-store.json'))
    check(returned['package']==rec['package'] and returned['installed_slot_verified'] and returned['desktop'] and
          re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',returned['run']) and returned['run']>d.name,'installed return')
    resume=store_live.summary(PRIVATE/'runs'/returned['run'])
    store_live.verify_start(resume,returned['counter']-1)
    check(resume['package']==rec['package'] and resume['no_host_payload'],'wrong return package')
    facts.update(rec);facts.update(readback=out,returned_store=returned,ram_only=True)
    return facts
def eligible(doc):
    if doc.get('sense'):
        import store_sense
        check(doc.get('motion') and store_sense.ready(doc['motion_runtime'].get('sense')),'ambient or actuator not ready')
    if doc.get('motion'):
        import store_motion
        check(doc.get('handset_av') and store_motion.ready(doc['motion_runtime']),'incomplete motion service lifecycle')
    if doc.get('handset_av'):
        from store_camera import av_ready
        check(av_ready(doc['av_runtime']),'incomplete rear camera and handset service startup')
    io=doc['io'];name=doc['device_name']
    check(all(doc[k] for k in ('ram_only','system_verified','private_bus','mounted','springboard','graphics','touch',
               'bt','clock','en0','sim_ready','adaptive_cpu','audio_apr','audio_sink','audio_cleanup','shutdown_dsp','orderly')) and
          not any(doc[k] for k in ('panic','data_error','audio_fault','automatic_tone')) and
          io['physical']==io['errors']==0 and io['checked']==io['bytes']>0 and
          min(io[k] for k in ('reads','writes','flushes'))>0 and
          name['bus']==2 and name['initialized'] and name['raphael'] and not name['preserved'],
          'incomplete candidate validation')
def report(d):
    facts=evidence(d,verified('root-store'),verified('system-radio'))
    write_json(ROOT/f'evidence/p1/store-candidate-{d.name}.json',facts)
    ram.log('candidate verdict',d.name,'io',facts['io'],'device name',facts['device_name'],
            'returned run',facts['returned_store']['run'])
    eligible(facts)
    return facts
def tested(stamp,root,system,parent):
    check(re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',stamp or ''),'invalid trial time')
    d=PRIVATE/'runs'/stamp
    facts=evidence(d,root,system,fsck=True)
    check(facts==read(ROOT/f'evidence/p1/store-candidate-{stamp}.json') and facts['package']==parent,
          'different trial, base slot or evidence')
    eligible(facts)
    resume=store_live.summary(PRIVATE/'runs'/facts['returned_store']['run'])
    store_live.clean_stop(resume)
    return safe(d/'kernel.macho'),pkg.camera_options(facts)
def main():
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=['run','preflight','report']);ap.add_argument('id')
    ap.add_argument('--rear-warmup',type=int,choices=(4,))
    ap.add_argument('--handset-av',action='store_true',help='rear-only AVC and on-demand handset microphone')
    ap.add_argument('--motion',action='store_true',help='passive persistent motion service, without test actions')
    ap.add_argument('--sense',action='store_true',help='adaptive light and on-demand ERM, no stimulus')
    ap.add_argument('--kernel-from-preflight',metavar='UTC',help='use the kernel of a verified, matching offline payload')
    ap.add_argument('--graphics-base',action='store_true',help='offline preflight of an otherwise unchanged G8 tree')
    a=ap.parse_args();private()
    if a.graphics_base and (a.action!='preflight' or a.kernel_from_preflight):ap.error('graphics base is preflight only')
    if a.action=='report' and (a.rear_warmup is not None or a.handset_av or a.motion or a.sense or a.kernel_from_preflight):ap.error('report reads the original payload')
    if a.sense and not a.motion:ap.error('--sense requires --motion')
    if a.motion and not a.handset_av:ap.error('--motion requires --handset-av')
    if a.handset_av and a.rear_warmup!=4:ap.error('--handset-av requires --rear-warmup 4')
    check(re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',a.id),'invalid identifier')
    if a.action=='report':return report(PRIVATE/'runs'/a.id)
    lock=scoped() if a.action=='run' else None
    d=PRIVATE/'runs'/stamp();d.mkdir(mode=0o700)
    ram.log('isolated store candidate',d.name,a.action)
    rec=prepare(a.id,d,rear_warmup=a.rear_warmup,handset_av=a.handset_av,motion=a.motion,sense=a.sense,
                kernel_from=a.kernel_from_preflight,graphics_base=a.graphics_base)
    if a.action=='preflight':return
    check(lock and store_dev.last(a.id)['operation']==rec['operation'] and
          digest(ram.trusted_boot('DEBUG'))==rec['boot_sha256'],'preflight stale')
    store_dev.enter(a.id)
    serial=ram.enter('DEBUG',True)
    try:
        ram.ready(serial,d)
        check(digest(safe(d/'ios.xnup'))==rec['payload_sha256'],'payload changed after preflight')
        result,raw=ram.run_payload(serial,d/'ios.xnup',d,0,6,dense_start=bool(rec.get('motion')))
        ram.ios_result(d,0,result,raw)
    finally:ram.finish_console(d)
    report(d)
if __name__=='__main__':main()
