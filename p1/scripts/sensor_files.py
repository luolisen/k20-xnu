"""Build an in-memory, read-only registry from this phone's offline snapshot.
No directory trees are extracted. The bundle stays inside the private RAM image.
"""
import argparse,hashlib,json,os,re,struct,subprocess,tempfile,zlib
from pathlib import Path
import slpi_inputs as s
from slpi_inputs import board,refs,check,digest,PRIVATE,P,ROOT,write_json
from wifi_sources import TAR,SHA
FILE='raphael-registry.bin'
UP='drivers/iommu/arm/arm-smmu/arm-smmu-qcom.c'
UP_HASH='a8ba34c18e75740495d64a15ad6ff94fec4265814f96d7068b9f4c5e45eb3663'
HR='3702396f3ef64a9e56af3aabc4d926f7007dd7ea'
REPO=P/'src/board-ref/hexagonrpc.git'
URL='https://github.com/linux-msm/hexagonrpc.git'
HEX={'apps_std.c':'7172bf087c65c546eca916c2e52a3e64f3f2e60e',
     'interface/adsp_listener.c':'d2197df2a547abdbf6ad148d2472c4b333ab7d98',
     'interface/apps_std.c':'67b3ace2c17ad9986cdda7f3e3a9f117547bb787',
     'iobuffer.c':'0c36df6ea6d365ebcd34776812576aeb20e1921c',
     'listener.c':'3414974e0c11630db5487beee000188e173b2684',
     'localctl.c':'f90f99e56a6ac4c950c0582425f6766f986498c4',
     'rpcd.c':'600237bfacd91e6186331c8da7af0a599bb34c2b',
     'rpcd_builder.c':'2488c6887c07eaa13fec8c5e718ccd060f878245'}
HDR=struct.Struct('<8sIIII')
REC=struct.Struct('<IIII112s')
def references():
    linux=P/'src/board-ref/linux-slim-7.0.14'/UP
    if not linux.exists():
        check(TAR.resolve()==TAR and digest(TAR)==SHA,'different Linux archive')
        raw=subprocess.check_output(['tar','-xOf',TAR,'linux-7.0.14/'+UP])
        check(hashlib.sha256(raw).hexdigest()==UP_HASH and linux.resolve()==linux,'wrong SMMU input')
        linux.parent.mkdir(mode=0o700,exist_ok=True,parents=True)
        with linux.open('xb') as out:out.write(raw)
    check(linux.resolve()==linux and digest(linux)==UP_HASH,'SMMU reference changed')
    check(REPO.resolve()==REPO,'unexpected repository path')
    if not REPO.exists():
        with tempfile.TemporaryDirectory(dir=P/'tmp') as temp:
            src=Path(temp)/'hexagonrpc.git'
            subprocess.run(['git','init','--bare','-q',src],check=True)
            subprocess.run(['git','-C',src,'fetch','--depth','1',URL,HR],check=True)
            subprocess.run(['git','-C',src,'update-ref','refs/heads/pinned',HR],check=True)
            src.rename(REPO)
    tree=subprocess.check_output(['git','-C',REPO,'ls-tree','-r',HR],text=True).splitlines()
    for path,blob in HEX.items():
        check('100644 blob '+blob+'\thexagonrpcd/'+path in tree,'Hexagon reference mismatch '+path)
        data=subprocess.check_output(['git','-C',REPO,'cat-file','blob',blob])
        check(hashlib.sha1(b'blob %d\0'%len(data)+data).hexdigest()==blob,'bad repository object')
    src=refs.source('drivers/soc/qcom/socinfo.c').read_text()
    h=refs.source('include/soc/qcom/socinfo.h').read_text()
    check(re.search(r'#define\s+SMEM_HW_SW_BUILD_ID\s+137\b',h) and
        all(x in src for x in ('HW_PLATFORM_F11 = 40','[HW_PLATFORM_F11] = "RAPHAEL"','#define BUILD_ID_LENGTH 32',
            'socinfo->v0_3.hw_platform','socinfo->v0_4.platform_version','socinfo->v0_6.hw_platform_subtype',
            'qcom_smem_get(QCOM_SMEM_HOST_ANY, SMEM_HW_SW_BUILD_ID, &size)')),'different SoC layout')
    return dict(hexagonrpc=HR,linux_smmu_sha256=UP_HASH,socinfo=refs.FILES['drivers/soc/qcom/socinfo.c'])
def encode(rows):
    header=[];body=bytearray();prev=(0,'')
    for group,name,data in rows:
        check(1<=group<=4 and re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,110}',name) and
              (group,name)>prev and len(data)<=61440 and (group==4 or (group==1 and name=='sensors_registry') or len(data)>0) and
              (group!=2 or name.endswith('.json')) and (group!=3 or name=='sns_reg_config') and
              (group!=4 or name in ('file1','file2','sns_reg_ctrl','sns_reg_version')),'registry name, order or size')
        prev=group,name
        header.append(REC.pack(group,len(body),len(data),len(name),name.encode('ascii')))
        body.extend(data)
    check(0<len(header)<=256 and len(body)<=512*1024,'registry archive bounds')
    records=b''.join(header)+body
    return HDR.pack(b'P1SRG001',len(header),len(body),zlib.crc32(records),0)+records
def build():
    board.verified()
    base=PRIVATE/'pre-p1';image=base/'persist.img'
    before=json.loads((base/'snapshot.json').read_bytes())['files'][image.name]['sha256']
    check(image.resolve()==image and digest(image)==before,'persist no longer matches initial snapshot')
    listing=subprocess.check_output(['7z','l','-slt',image],text=True)
    rows=[];reg='sensors/registry/registry/'
    for chunk in listing.split('\n\n'):
        kv=dict(x.split(' = ',1) for x in chunk.splitlines() if ' = ' in x)
        key=kv.get('Path','')
        if key.startswith(reg):group=1;name=key[len(reg):]
        elif key in ('sensors/registry/'+t for t in ('file1','file2','sns_reg_ctrl','sns_reg_version')):
            group=4;name=key.split('/')[-1]
        else:continue
        check(re.fullmatch('[A-Za-z0-9_][A-Za-z0-9_.-]{0,110}',name) and kv['Folder']=='-' and
              kv['Links']=='1' and kv['Mode'].startswith('-') and kv['Symbolic Link']=='' and
              0<=int(kv['Size'])<=61440,'unexpected registry entry')
        b=subprocess.check_output(['7z','x','-so','-spd',image,key])
        check(len(b)==int(kv['Size']),'short read from registry')
        rows.append((group,name,b))
    check(digest(image)==before,'persist changed during extraction')
    root=board.INPUT/'vendor/etc/sensors'
    rows.extend((2,f.name,f.read_bytes()) for f in (root/'config').iterdir() if f.suffix=='.json')
    rows.append((3,'sns_reg_config',(root/'sns_reg_config').read_bytes()))
    counts=[sum(k==i for k,_,_ in rows) for i in range(1,5)]
    check(counts==[158,41,1,4] and sum(len(b) for k,_,b in rows if k==1)==60763,'unexpected registry inventory')
    index={(k,n):v for k,n,v in rows}
    check(index[4,'sns_reg_ctrl']==b'END:AP\n' and
          index[4,'sns_reg_version'].rstrip(b'\0')==index[3,'sns_reg_config'].splitlines()[0] and
          all((1,n) in index for n in ('ak0991x_0_platform.config','icm4x6xx_0_platform.config')),
          'registry has not completed AP preparation')
    return encode(sorted(rows)),counts
def validate(tree,expected):
    from store_root import U
    path=tree/'fw'/FILE
    check(tree==U/'root-device' and path.resolve()==path and path.is_file() and
          (path.stat().st_mode&0o777)==0o600 and path.read_bytes()==expected,'unexpected sensor archive')
def stage(tree,blob):
    from store_root import U
    dst=tree/'fw'/FILE
    check(tree==U/'root-device' and dst.resolve()==dst and (tree/'fw'/s.FILE).is_file(),'sensor RAM volume only')
    with dst.open('xb') as out:out.write(blob)
    dst.chmod(0o600)
    validate(tree,blob)
if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--stage',type=Path)
    args=ap.parse_args()
    ref=references()
    data,counts=build()
    if args.stage:stage(args.stage.absolute(),data)
    else:write_json(ROOT/'evidence/p1/sensor-files-inputs.json',dict(**ref,counts=counts,bytes=len(data),
        inventory_checked=True,source_unchanged=True,includes_private_sensor_data=True,physical_write=False))
    print('Sensor archive',counts,len(data),'bytes, offline snapshot unchanged')
