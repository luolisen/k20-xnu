"""Recovery-side transport for this handset. All writes have fixed, signed-off
input spans, a matching source file and an immediate independent readback.
The Android probe uses binaries compiled without any write operation.
"""
import csv,fcntl,hashlib,json,os,re,secrets,struct,subprocess,sys,time
from datetime import datetime,timezone
from pathlib import Path
from snapshot import ROOT,PRIVATE,check,save
from ios_images import digest
from store_layout import STORE,BLK,MIB,TAIL,DATA,SLOT,board_layout,private
import ram,rescue,recovery_archive as arc,store_transfer as tx,store_package,gpt
from ram import log,PRE
from store_slot import activation
BOOT='/dev/block/sde49'
TARGETS={'boot':BOOT,'userdata':arc.DATA}
REM=arc.TMP
PROTECTED=('metadata','persist','persistbak','fsg','fsc','modemst1','modemst2')
def stamp():return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
def scoped():
    private()
    fd=(PRIVATE/'ram.lock').open('a');fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    return fd
def write_json(path,doc):
    check(path.parent.resolve()==path.parent and not path.is_symlink(),'invalid record path')
    tmp=path.with_name('.'+path.name+'.'+secrets.token_hex(6))
    with tmp.open('x') as f:
        json.dump(doc,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
    tmp.replace(path)
    fd=os.open(path.parent,os.O_RDONLY)
    try:os.fsync(fd)
    finally:os.close(fd)
def make_transaction():
    root=STORE/'operations';root.mkdir(mode=0o700,exist_ok=True)
    check(root.resolve()==root and root.stat().st_uid==os.getuid() and not root.stat().st_mode&0o077,'unsafe operations folder')
    d=root/stamp();d.mkdir(mode=0o700)
    return d
def same_recovery():
    arc.guard()
    check(arc.shell('stat -f -c %T /tmp')=='tmpfs' and arc.shell('readlink -f '+REM)==REM,'recovery tool path')
    check(arc.shell('blockdev --getro '+BOOT)=='1','boot is not write protected')
    for name,node in TARGETS.items():
        ref,cap,start=tx.disk(name)
        values=arc.shell('cat /sys/class/block/'+ref+'/start; blockdev --getsize64 '+node+'; blockdev --getss '+node)
        check(values.split()==[str(start),str(cap),str(BLK)] and
              arc.shell('readlink -f /dev/block/bootdevice/by-name/'+name)==node,'partition identity changed')
    check(arc.shell('cat /sys/class/power_supply/battery/capacity').isdigit(),'unavailable battery')
    soc,temp=map(int,arc.shell('cat /sys/class/power_supply/battery/capacity /sys/class/power_supply/battery/temp').split())
    check(40<=soc<=100 and 50<=temp<420,'recovery battery condition')
    return (soc,temp)
def prepare_android(out):
    rescue.android_guard()
    check(len(gpt.capture())==6,'live GPT')
    image,_=rescue.ramdisk()
    stock=ram.stock_for_boot()
    check('OKAY' in ram.fb(stock,'boot',image,timeout=70),'temporary recovery boot')
    time.sleep(2);rescue.wait_recovery()
    fs,main=arc.prep(out)
    arc.shell('blockdev --setro '+BOOT)
    log('recovery battery and both read-only targets',*same_recovery())
    return fs,main
def fresh_workspace():
    # An interrupted recovery may still contain receivers with valid streams.
    # Never trust or delete an old tree. Allocate a new private tmpfs directory.
    global REM
    arc.guard(False)
    check(arc.shell('stat -f -c %T /tmp')=='tmpfs' and arc.shell('readlink -f /tmp')=='/tmp','wrong RAM filesystem')
    REM=arc.TMP='/tmp/k20-rollback-'+secrets.token_hex(12)
    arc.shell('umask 077; mkdir -m 700 '+REM)
    check(arc.shell('stat -f -c %T '+REM)=='tmpfs' and arc.shell('readlink -f '+REM)==REM and
          arc.shell('stat -c %u:%a '+REM)=='0:700','workspace')
    arc.shell('blockdev --setro '+BOOT+' && blockdev --setro '+arc.DATA)
    same_recovery();arc.runtime()

def prepare_installed(package):
    # Accept the exact installed boot package, including all zero padding.
    info=rescue.verify_recovery(package)
    check(info['same_usb_identity'] and info['tmp_filesystem']=='tmpfs' and info['memory_mib']>=1536 and
          info['boot_matches_package']==package and info['recovery_matches_backup'] and '/data' not in info['mounts'],
          'wrong installed recovery state')
    fresh_workspace()
def read_blocks(first,n):
    check(type(first)==type(n)==int and 0<=first and 0<n<=1024 and (first+n)*BLK<=arc.capacity(),'read range')
    data=rescue.query(f'dd if={arc.DATA} bs=4096 skip={first} count={n} 2>/dev/null',60)
    check(len(data)==n*BLK,'short read')
    return data
def guards():
    geo=board_layout()
    # Never touch these gaps between slots, system images and the footer.
    points=[2,SLOT//BLK-1,SLOT//BLK+2,DATA//BLK-1]
    h=hashlib.sha256()
    for p in points:h.update(read_blocks(p,1))
    end=DATA+geo.data_length
    return h.hexdigest(),tail_hash(end,geo.size-end)
def tail_hash(start,n):
    check(start>=DATA+board_layout().data_length and n>=TAIL and start+n==arc.capacity() and not (start|n)%BLK,'footer range')
    out=arc.shell(f'dd if={arc.DATA} bs=4096 skip={start//BLK} count={n//BLK} 2>/dev/null | sha256sum',100).split()[0]
    check(re.fullmatch('[a-f0-9]{64}',out),'missing footer digest')
    return out
def active_record(package):
    base,meta=store_package.verify(package,full=False)
    off,n=activation(board_layout(),meta['record']['slot'])
    check(read_blocks(off//BLK,n//BLK)==(base/'activation.bin').read_bytes(),'activation mismatch')
    return meta
def headers(clean=True):
    geo=board_layout()
    pair=(read_blocks(DATA//BLK,1)[1024:1536],read_blocks(DATA//BLK+geo.sectors-1,1)[3072:3584])
    for i,raw in enumerate(pair):
        check(raw[:4]==b'HX\0\5' and struct.unpack_from('>II',raw,40)==(BLK,geo.sectors),'HFSX volume bounds')
        if not i:
            flags=struct.unpack_from('>I',raw,4)[0]
            check((flags&0xe000)==0x2000 and (not clean or flags&0x100),'unsafe HFSX state')
    return hashlib.sha256(b''.join(pair)).hexdigest()
def backup_protected(out=None):
    with (ROOT/'evidence/android-gpt.tsv').open() as f:
        rows=list(csv.DictReader(f,delimiter='\t'))
    result={}
    if out:out.mkdir(mode=0o700)
    for name in PROTECTED:
        rec,=[r for r in rows if r['partition_name']==name]
        node=rec['linux_node'];n=int(rec['size_bytes'])
        check(rec['android_by_name_geometry_and_name']=='match' and re.fullmatch(r'sd[a-f]\d+',node) and
              0<n<=128*MIB and rec['logical_block_bytes']=='4096','recovery copy reference '+name)
        dev='/dev/block/'+node
        check(arc.shell('readlink -f /dev/block/bootdevice/by-name/'+name)==dev and
              arc.shell('cat /sys/class/block/'+node+'/start; blockdev --getsize64 '+dev).split()==
              [str(8*int(rec['start_lba'])),str(n)],'unexpected protected partition')
        sig=arc.shell('sha256sum '+dev,120).split()[0]
        check(re.fullmatch('[a-f0-9]{64}',sig),'recovery checksum')
        if out:
            value=rescue.query('cat '+dev,180)
            save(out,name+'.img',value,n,sig)
            check(arc.shell('sha256sum '+dev,120).split()[0]==sig,'protected partition changed during capture')
        result[name]=sig
    if out:write_json(out/'verification.json',dict(hashes=result,source=(PRE/'.target').read_text()))
    return result
class Program:
    def __init__(self,job,dest,readonly):
        self.job=job;self.token=secrets.token_hex(16);self.readonly=readonly
        self.tool=tx.compile_job(job,dest,self.token,readonly=readonly)
        self.remote=job.name+'-'+self.token[:10]
        arc.push(self.tool,self.remote,'700')
        self.inspect()
    def cmd(self,action):
        check(action in ('inspect','verify','apply') and (action!='apply' or not self.readonly),'read-only transport')
        return REM+'/'+self.remote+' '+action+' '+self.token
    def inspect(self):
        check(arc.shell('sha256sum '+REM+'/'+self.remote).split()[0]==digest(self.tool),'changed receiver')
        check(arc.shell(self.cmd('inspect'),240)==f'inspected {self.job.size} bytes in {len(self.job.spans)} ranges','extent inspection')
    def verify(self):
        self.inspect()
        tx.verify_bytes(['adb','-d','shell','-T',self.cmd('verify')],self.job.sha256,self.job.size)
        log('independent SHA-256 readback passed',self.job.name,self.job.size)
    def apply(self,txn):
        check(not self.readonly and isinstance(txn,Journal) and txn.authorizes(self.job),'wrong transfer or journal state')
        j=self.job;j.validate();same_recovery();self.inspect()
        check(arc.shell('cat /proc/sys/kernel/random/boot_id')==txn.recovery_id,'recovery has changed')
        if txn.retry:
            check(txn.pending and txn.i<len(txn.jobs) and txn.jobs[txn.i]==j,'bad recovery transition')
            txn.retry=False
        else:txn.mark(j,'writing')
        dest=TARGETS[j.target]
        try:
            arc.shell('blockdev --setrw '+dest)
            check(arc.shell('blockdev --getro '+dest)=='0','still read-only')
            tx.send(['adb','-d','shell','-T',self.cmd('apply')],j.blocks(),j.sha256,j.size)
        finally:
            check(ram.from_phone(ram.run(['adb','-d','get-serialno'],5)) and arc.shell('getprop ro.twrp.version').startswith('3.7.1') and
                  arc.shell('cat /proc/sys/kernel/random/boot_id')==txn.recovery_id,'recovery target lost')
            arc.shell('blockdev --setro '+dest)
        same_recovery()
        self.verify()
        txn.mark(j,'verified')
class Journal:
    def __init__(self,d,action,package,archive,jobs,previous=None,*,baseline=None):
        self.path=d/'journal.json'
        check(not self.path.exists(),'transaction exists')
        self.jobs=tuple(jobs);self.i=0;self.pending=False;self.retry=False
        self.recovery_id=arc.shell('cat /proc/sys/kernel/random/boot_id')
        check(re.fullmatch('[0-9a-f-]{36}',self.recovery_id),'recovery session id')
        self.doc=dict(operation=d.name,action=action,package=package,rollback=archive,previous=previous,
                      source=(PRE/'.target').read_text(),started=stamp(),recovery_id=self.recovery_id,
                      plan=self.plan(self.jobs),baseline=baseline,events=[])
        write_json(self.path,self.doc)
    @staticmethod
    def plan(jobs):
        return [dict(op=j.name,sha256=j.sha256,size=j.size,slot=j.slot) for j in jobs]
    @staticmethod
    def progress(doc,jobs):
        check('completed' not in doc and doc['plan']==Journal.plan(jobs),'completed or changed transaction')
        events=doc['events']
        check(isinstance(events,list) and len(events)<=2*len(jobs),'transaction events')
        for k,item in enumerate(events):
            check(item['op']==jobs[k//2].name and item['event']==('writing','verified')[k%2] and
                  re.fullmatch('[0-9]{8}T[0-9]{6}Z',item['time']),'out-of-order transfer event')
        return len(events)//2,bool(len(events)%2)
    @classmethod
    def reopen(cls,path,doc,jobs):
        self=cls.__new__(cls);self.jobs=tuple(jobs);self.path=path
        check(path.resolve()==path and json.loads(path.read_text())==doc and doc['source']==(PRE/'.target').read_text() and
              path.parent.name==doc['operation'],'journal changed during inspection')
        self.i,self.pending=cls.progress(doc,self.jobs)
        self.retry=self.pending
        self.recovery_id=arc.shell('cat /proc/sys/kernel/random/boot_id')
        check(re.fullmatch('[0-9a-f-]{36}',self.recovery_id),'recovery session id')
        self.doc=doc
        self.doc.setdefault('resumptions',[]).append(dict(time=stamp(),recovery_id=self.recovery_id,
            verified=self.i,pending=self.pending))
        write_json(path,self.doc)
        return self
    def authorizes(self,j):
        return (not self.pending or self.retry) and self.i<len(self.jobs) and self.jobs[self.i]==j
    def mark(self,j,event):
        check(self.i<len(self.jobs) and j==self.jobs[self.i] and event==('verified' if self.pending else 'writing'),'invalid operation transition')
        self.doc['events'].append(dict(time=stamp(),op=j.name,event=event))
        write_json(self.path,self.doc)
        self.pending=not self.pending
        if not self.pending:self.i+=1
    def finish(self):
        check(not self.pending and self.i==len(self.jobs),'incomplete transaction')
        self.doc['completed']=stamp()
        write_json(self.path,self.doc)
def programs(jobs,d,readonly=False):
    check(d.resolve()==d and not d.exists(),'program directory')
    d.mkdir(mode=0o700)
    return [Program(j,d,readonly) for j in jobs]
def android_return():
    check(ram.from_phone(ram.run(['adb','-d','get-serialno'],5)) and rescue.sh('getprop ro.twrp.version'),'wrong recovery')
    ram.run(['adb','-d','reboot'],15)
    time.sleep(3);ram.back()
    check(len(gpt.capture())==6,'return GPT mismatch')
