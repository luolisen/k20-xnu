"""Extract allowlisted board inputs from verified offline copies as a non-root VM user."""
from pathlib import Path
import hashlib,json,mmap,os,re,shutil,struct,subprocess,tempfile
P=Path('/media/psf/ExStorage/k20-xnu-p1/private/board-config')
DEB='erofs-utils_1.9.1-1_arm64.deb'
TOOL_SHA='6f810b2b557a2cf72a4abd20c05386fcf925671294f0e2f0c279b73b865fedb3'
FILES={
    '/etc':r'(?:mixer_paths[_a-z0-9]*\.xml|audio_platform_info[_a-z0-9]*\.xml|audio_policy_configuration[_a-z0-9]*\.xml|audio_tuning_mixer_tavil\.txt|libnfc-(?:nxp|nci)\.conf)',
    '/etc/audio':r'audio_policy_configuration\.xml',
    '/etc/sensors':r'(?:hals\.conf|sns_reg_config)',
    '/etc/sensors/config':r'[a-z0-9_]+\.json',
    '/etc/sensors/proto':r'sns_[a-z0-9_]+\.proto',
}
FAT=r'::/image/(slpi_rp\.(?:b\d\d|mdt)|slpi(?:r|us)\.jsn)'

def require(ok,msg):
    if not ok:raise RuntimeError(msg)

def run(*argv):
    process=subprocess.run(argv,capture_output=True,timeout=180)
    if process.returncode:
        raise RuntimeError('offline reader failed: '+Path(argv[0]).name+' '+str(process.returncode)+' '+
                           process.stderr.decode('utf8','replace')[:240])
    return process.stdout

def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def erofs_volumes(disk):
    # A stale ext signature was found at byte 1080. Use only complete, aligned
    # EROFS volumes with checked bounds and successful erofs-utils verification.
    found=[]
    with disk.open('rb') as f,mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as m:
        cursor=0
        while True:
            index=m.find(b'\xe2\xe1\xf5\xe0',cursor)
            if index<0:break
            cursor=index+4
            if index%4096!=1024 or index+128>len(m):continue
            start=index-1024
            log=m[index+12];blocks=struct.unpack_from('<I',m,index+36)[0]
            require(log==12 and blocks and start+blocks*4096<=len(m),'incomplete EROFS')
            require(not found or found[-1]['end']<=start,'overlapping EROFS')
            found.append(dict(start=start,end=start+blocks*4096,blocks=blocks))
    require(found,'missing EROFS')
    return found

def entries(data):
    require(b'directory' in data and b'NID TYPE  FILENAME' in data,'not an EROFS listing')
    items={}
    for line in data.decode('utf-8').splitlines():
        item=re.fullmatch(r'\s*(\d+)\s+(\d+)\s+([A-Za-z0-9+@_.-]{1,140})',line)
        if not item:continue
        nid,kind,name=item.groups()
        if name in ('.','..'):continue
        require(name not in items,'duplicate directory entry')
        items[name]=(int(nid),int(kind))
    require(items,'empty EROFS directory')
    return items

def save(root,records,name,data,**facts):
    require(re.fullmatch(r'(vendor|modem)/[0-9A-Za-z_./+-]+',name) and
            all(k not in ('','.','..') for k in name.split('/')) and name not in records and
            0<len(data)<=64<<20,'invalid board member')
    dst=root/name;dst.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    require(dst.resolve()==dst,'unsafe target')
    with dst.open('xb') as stream:stream.write(data)
    h=hashlib.sha256(data).hexdigest()
    require(sha(dst)==h,'board member readback')
    records[name]=dict(bytes=len(data),sha256=h,**facts)

def vendor(disk,tools,root,records):
    volumes=erofs_volumes(disk);matches=0
    for v in volumes:
        off='--offset='+str(v['start'])
        def dump(*args):
            return run(tools/'dump.erofs',off,*args,disk)
        run(tools/'fsck.erofs',off,'--extract',disk)
        v['checked_all_files']=True
        top=entries(dump('--ls','--path=/'))
        v['vendor']=all(top.get(k,(0,0))[1]==2 for k in ('etc','firmware','lib64','dsp'))
        if not v['vendor']:continue
        matches+=1
        for directory,pattern in FILES.items():
            names=entries(dump('--ls','--path='+directory))
            for key,(nid,kind) in sorted(names.items()):
                if not re.fullmatch(pattern,key):continue
                require(kind==1,'non-regular board input')
                path=directory+'/'+key
                data=dump('--cat','--path='+path)
                require(data==dump('--cat','--nid='+str(nid)),'path/inode mismatch')
                save(root,records,'vendor'+path,data,nid=nid,volume_start=v['start'])
    require(matches==1 and all('vendor/etc/'+s in records for s in
        ('mixer_paths_tavil.xml','audio_platform_info.xml','libnfc-nxp.conf','sensors/config/sm8150_ak991x_0.json')),
        'required vendor files absent or ambiguous')
    return volumes

def sensor_firmware(disk,root,records,tmp):
    names=run('/bin/mdir','-b','-i',disk,'::/image/').decode('utf8').splitlines()
    for path in names:
        match=re.fullmatch(FAT,path)
        if not match:continue
        name=match[1];target=tmp/name
        run('/bin/mcopy','-i',disk,path,target)
        require(target.resolve()==target and target.is_file() and target.stat().st_size<=64<<20,'firmware input')
        data=target.read_bytes()
        require(run('/bin/mtype','-i',disk,path)==data,'firmware differs between reads')
        save(root,records,'modem/image/'+name,data)
    require('modem/image/slpi_rp.mdt' in records and 'modem/image/slpi_rp.b00' in records,'missing sensor firmware')

def main():
    require(os.getuid()!=0 and P.resolve()==P,'unprivileged reader required')
    os.umask(0o077)
    meta=json.loads((P/'vendor.json').read_bytes())
    volumes={'vendor':meta,**meta['firmware']}
    require(set(volumes)=={'vendor','dsp','modem'},'missing volumes')
    package=P.parents[1]/'downloads'/DEB
    require(package.resolve()==package and sha(package)==TOOL_SHA,'unexpected erofs-utils package')
    records={};report=dict(tool=DEB,tool_sha256=TOOL_SHA,inputs={},files=records)
    with tempfile.TemporaryDirectory() as td,tempfile.TemporaryDirectory(dir=P,prefix='.board-') as output:
        tmp=Path(td);root=Path(output)/'files';root.mkdir()
        run('/usr/bin/dpkg-deb','-x',package,tmp/'reader')
        tools=tmp/'reader/usr/bin'
        for name,rec in volumes.items():
            disk=tmp/(name+'.img');src=P/disk.name
            require(src.resolve()==src and src.stat().st_size==rec['bytes'] and rec['block_read_only'] and
                    rec['device_contents_written'] is False,'wrong volume')
            shutil.copyfile(src,disk)
            require(sha(disk)==rec['sha256'],'VM copy mismatch')
            disk.chmod(0o400)
            print(name,'verified',flush=True)
            if name=='vendor':report['erofs']=vendor(disk,tools,root,records)
            if name=='dsp':
                listing=run('/sbin/debugfs','-R','ls -p /sdsp',disk)
                require(b'/libchre_slpi_skel.so/' in listing,'unexpected DSP directory')
                report['sdsp_directory_verified']=True
            if name=='modem':sensor_firmware(disk,root,records,tmp)
            require(sha(disk)==rec['sha256'],'volume changed')
            report['inputs'][name]=rec['sha256']
            disk.unlink()
        dst=P/'board-inputs'
        if dst.exists():
            require(dst.resolve()==dst and json.loads((dst/'manifest.json').read_bytes())==report and
                    all((dst/k).resolve()==dst/k and sha(dst/k)==v['sha256'] for k,v in records.items()),
                    'existing board inputs differ')
        else:
            require(not dst.is_symlink(),'unsafe board directory')
            (root/'manifest.json').write_text(json.dumps(report,indent=2,sort_keys=True)+'\n')
            root.rename(dst)
        print('EROFS',report['erofs'],'files',len(records),'total',sum(f['bytes'] for f in records.values()))
if __name__=='__main__':main()
