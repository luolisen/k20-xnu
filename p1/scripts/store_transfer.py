"""Build separate, immutable recovery programs for specific verified ranges.
All placement is relative to a single GPT partition. No operator-supplied path
or numeric address is accepted by the recovery binary. Local replay compiles
the same validation and transfer loop for an ordinary file instead.
"""
import csv,hashlib,json,os,re,secrets,shutil,struct,subprocess,sys
from pathlib import Path
from dataclasses import dataclass
from snapshot import ROOT,PRIVATE,check
from pack_ram import P
from ios_images import digest
from ram import PRE,log
from store_layout import BLK,MIB,GIB,PREFIX,DATA,SLOT,TAIL,STORE,board_layout,ranges,transfer,fsck
from store_slot import activation
from local_cache import bind_geometry
import recovery_archive as arc
from gpt import validate
KINDS={'system':1,'record':2,'seed':3,'restore':4,'boot':5}
@dataclass(frozen=True)
class Job:
    name:str
    file:Path
    slot:int
    spans:tuple
    sha256:str
    @property
    def size(self):return sum(n for _,n in self.spans)
    @property
    def target(self):return 'boot' if self.name=='boot' else 'userdata'
    @property
    def capacity(self):return disk(self.target)[1]
    def validate(self):
        layout=board_layout()
        check(self.name in KINDS and type(self.slot)==int and self.slot in (0,1),'unknown job')
        check(0<len(self.spans)<=2000000 and re.fullmatch('[a-f0-9]{64}',self.sha256),'missing digest or spans')
        check(self.file.is_file() and not self.file.is_symlink() and self.file.resolve()==self.file and
              self.file.stat().st_nlink==1 and self.file.stat().st_uid==os.getuid() and not self.file.stat().st_mode&0o077,'unsafe source')
        n=self.file.stat().st_size
        if self.name=='system':check(self.spans==(layout.system(self.slot,n),),'system extent')
        elif self.name=='record':check(self.spans==(activation(layout,self.slot),) and n==8192,'record extent')
        elif self.name=='seed':
            check(n==layout.data_length and self.slot==0 and self.file==STORE/'empty.hfsx' and
                self.spans==tuple((DATA+o,l) for o,l in ranges(self.file)),'seed extent')
        elif self.name=='restore':
            check(self.slot==0 and self.size==n and self.spans[0][0]==0 and sum(self.spans[-1])==layout.size,'restore edges')
        else:check(self.spans==((0,self.capacity),) and n==self.capacity,'boot length')
        end=-1;cap=self.capacity
        for a,b in self.spans:
            check(type(a)==type(b)==int and a>end and a>=0 and b>0 and not (a|b)%BLK and b<=cap-a,'boundary check')
            end=a+b
        check(self.input_digest()==self.sha256,'changed '+self.name+' input')
        return self
    def blocks(self):
        with self.file.open('rb') as f:
            for off,length in self.spans:
                if self.name=='seed':f.seek(off-DATA)
                while length:
                    b=f.read(min(length,4*MIB));check(b,'short transfer input')
                    yield b;length-=len(b)
            if self.name!='seed':check(not f.read(1),'extra transfer input')
    def input_digest(self):
        if self.name!='seed':return digest(self.file)
        return transfer(self.file,[(a-DATA,b)for a,b in self.spans])

def disk(name):
    check(name in ('userdata','boot'),'partition whitelist')
    with (ROOT/'evidence/android-gpt.tsv').open() as f:
        row,=[r for r in csv.DictReader(f,delimiter='\t') if r['partition_name']==name]
    node=row['linux_node'];lun=row['lun']
    check(node=={'userdata':'sda31','boot':'sde49'}[name] and row['android_by_name_geometry_and_name']=='match' and
          row['logical_block_bytes']=='4096','partition reference')
    info,=[x for x in json.loads((ROOT/'evidence/android-gpt-checks.json').read_text()) if x['lun']==lun]
    folder=PRE/'gpt';manifest=json.loads((folder/'manifest.json').read_text())
    def data(side):
        p=folder/(lun+'-'+side+'.bin');check(digest(p)==manifest[p.name],'saved GPT digest');return p.read_bytes()
    [(i,n,a,b)]=[r for r in validate(data('head'),data('tail'),info) if r[1]==name]
    check(i==int(row['index']) and a==int(row['start_lba']) and b==int(row['end_lba_inclusive']) and
          (b-a+1)*BLK==int(row['size_bytes']),'conflicting GPT records')
    if name=='boot':check((PRE/'boot.img').stat().st_size==(b-a+1)*BLK,'boot backup geometry')
    else:check(bind_geometry()[:2]==(a,b),'installation geometry')
    return node,(b-a+1)*BLK,a*8

def package_jobs(out,meta,initial=False):
    layout=board_layout();slot=meta['record']['slot']
    def entry(which,name,regions):
        return Job(which,out/name,slot,tuple(regions),meta['files'][name]['sha256'])
    jobs=[entry('system','system-radio.apfs',[layout.system(slot,meta['record']['system_length'])])]
    if initial:
        check(slot==0 and not meta['parent'] and meta['record']['generation']==1,'initial slot required')
        seed=json.loads((STORE/'seed.json').read_text())
        check(seed['partition_bytes']==layout.size and seed['volume_sectors']==layout.sectors and seed['replayed_fsck'],'invalid seed')
        fsck(STORE/'empty.hfsx',layout)
        jobs.append(Job('seed',STORE/'empty.hfsx',0,tuple((DATA+o,n) for o,n in seed['ranges']),seed['sha256']))
    jobs.extend([entry('record','activation.bin',[activation(layout,slot)]),entry('boot','boot.padded',[(0,disk('boot')[1])])])
    return [j.validate() for j in jobs]

def install_order(jobs):
    # The verified boot refuses the old Android superblocks. A loss of
    # power after conversion begins must not launch Android on partial HFSX.
    check([j.name for j in jobs]==['system','seed','record','boot'] and
          all(j.slot==0 for j in jobs),'unexpected installation plan')
    return [jobs[3],jobs[0],jobs[1],jobs[2]]

def rollback_jobs(run):
    import runpy
    audit=runpy.run_path(str(ROOT/'p1/scripts/audit-archive.py'))
    d,meta,spans=audit['verify'](run)
    cert=json.loads((d/'audit.json').read_text())
    check(cert['run']==run and cert['manifest_sha256']==digest(d/'manifest.json') and cert['fsck_dry_run'] and
        cert['mac_sparse_restore_readback'] and cert['missing_allocated_blocks']==0 and cert['ranges']==len(spans)
        and cert['archive_bytes']==meta['covered_bytes'] and cert['primary_and_secondary_superblocks'],'rollback verification')
    return [Job('restore',d/'userdata.stream',0,tuple(spans),meta['stream_sha256']).validate(),
            Job('boot',PRE/'boot.img',0,((0,disk('boot')[1]),),meta['boot_sha256']).validate()]

def compile_job(job,dest,session,local=False,readonly=False):
    check(dest.is_dir() and dest.resolve()==dest and not dest.stat().st_mode&0o077 and
          re.fullmatch(r'[0-9a-f]{32}',session),'build directory or transfer token')
    node,size,start=disk(job.target)
    folder=dest/(job.name+('-local' if local else '-recovery'));folder.mkdir(mode=0o700)
    fields=dict(OP=KINDS[job.name],CAPACITY=size,DATA_SIZE=disk('userdata')[1],BOOT_SIZE=disk('boot')[1],
                SYSTEM_SIZE=job.size if job.name=='system' else 0,START512=start,SLOT=job.slot)
    h=''.join(f'#define {k} {v}ULL\n' for k,v in fields.items())
    h+=f'#define SESSION "{session}"\nstatic const struct span runs[]={{\n'
    for o,n in job.spans:
        check(type(o)==type(n)==int and 0<=o<1<<48 and 0<n<1<<48,'invalid job integers')
        h+='{'+str(o)+'ULL,'+str(n)+'ULL},\n'
    (folder/'transfer-config.h').write_text(h+'};\n')
    out=folder/'transfer'
    cc=['cc','-DP1_FILE_TEST=1','-fsanitize=address,undefined','-fno-sanitize-recover=all'] if local else [
        str((P/'tools/bin/ld.lld').resolve().parent/'aarch64-linux-android28-clang'),'-static']
    if readonly:cc.append('-DP1_READ_ONLY=1')
    subprocess.run(cc+['-std=c11','-O2','-Wall','-Wextra','-Werror','-I',folder,ROOT/'p1/src/store-transfer.c','-o',out],check=True)
    if not local:
        b=out.read_bytes()
        check(b[:6]==b'\x7fELF\2\1' and struct.unpack_from('<H',b,18)[0]==183 and
              ('/dev/block/'+node).encode() in b and session.encode() in b,'wrong recovery program')
        check(not any(('/dev/block/'+n).encode() in b for n in ['sda28','sda19',('sda31' if node=='sde49' else 'sde49')]),'extra target')
    return out

def send(program,source,sha256,size,*,timeout=1800):
    import tempfile
    with tempfile.TemporaryFile() as err:
        proc=subprocess.Popen(program,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=err)
        total=0;h=hashlib.sha256();start=__import__('time').monotonic()
        try:
            for x in source:
                check(len(x)>0 and total+len(x)<=size,'transfer input overrun')
                check(__import__('time').monotonic()-start<timeout,'transfer deadline')
                check(proc.stdin.write(x)==len(x),'short stream write')
                total+=len(x);h.update(x)
            proc.stdin.close()
            status=proc.wait(timeout=180)
            err.seek(0);msg=err.read(1024)
            check(status==0 and not msg and proc.stdout.read()==f'verified {size} bytes\n'.encode(),'transfer receiver did not confirm '+str(status))
            check(total==size and h.hexdigest()==sha256,'source digest changed during transfer')
        finally:
            if proc.poll() is None:proc.kill();proc.wait()
            if not proc.stdin.closed:
                try:proc.stdin.close()
                except BrokenPipeError:pass
            proc.stdout.close()
def verify_bytes(program,expected,length):
    import tempfile
    with tempfile.TemporaryFile() as err:
        proc=subprocess.Popen(program,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=err)
        h=hashlib.sha256();total=0
        try:
            while data:=proc.stdout.read(4*MIB):
                total+=len(data);check(total<=length,'read overrun');h.update(data)
            status=proc.wait(timeout=120)
            err.seek(0);msg=err.read(1024)
            check(status==0 and not msg and total==length and h.hexdigest()==expected,'independent readback digest mismatch')
        finally:
            if proc.poll() is None:proc.kill();proc.wait()
            proc.stdout.close()
def replay_job(job,tool,img):
    check(img.resolve()==img and img.is_file() and img.stat().st_nlink==1 and img.stat().st_size==job.capacity,'wrong replay image')
    send([tool,'apply',img],job.blocks(),job.sha256,job.size)
    verify_bytes([tool,'verify',img],job.sha256,job.size)
    check(transfer(img,job.spans)==job.sha256,'independent host replay readback')
    log(job.name,'file-backed transfer and independent SHA-256 PASS',job.size)
