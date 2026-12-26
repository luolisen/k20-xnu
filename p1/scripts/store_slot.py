"""Immutable per-slot activation records and locally generated UEFI binding.
No connected device access. Never accept a filesystem FIEMAP as a slot map.
"""
import hashlib,json,os,re,secrets,struct,zlib
from pathlib import Path
from snapshot import check
from store_layout import Layout,board_layout,STORE,BLK,MIB,SLOT,DATA,TAIL
from local_cache import descriptor,bind_geometry
from ios_images import digest
PREFIX=struct.Struct('<8sII6Q16s32s32s32s32s')
MAGIC=b'K20STO01'
def activation(layout,slot):
    first,_=layout.system(slot,BLK)
    off=slot*SLOT
    check(off+2*BLK<=first and first<DATA,'record allocation')
    return off,2*BLK
def mapping(geometry,layout,slot,n,crc):
    first,size=layout.system(slot,n)
    check((geometry[1]-geometry[0]+1)*BLK==layout.size,'different userdata')
    return descriptor(geometry,size,crc,[(0,first//BLK,size//BLK)])
def slot_record(layout,slot,generation,store_id,mapdata,system,root,kernel):
    start,n=layout.system(slot,system.stat().st_size)
    check(type(generation)==int and 1<=generation<2**63 and len(store_id)==16 and any(store_id),'store generation or identity')
    check(len(mapdata)==92,'static map must have exactly one extent')
    content=PREFIX.pack(MAGIC,1,slot,generation,layout.size//BLK,DATA//BLK,layout.sectors,start//BLK,n//BLK,
                        store_id,bytes.fromhex(digest(system)),bytes.fromhex(digest(root)),bytes.fromhex(digest(kernel)),
                        hashlib.sha256(mapdata).digest())
    raw=content.ljust(BLK-4,b'\0')
    return raw+struct.pack('<I',zlib.crc32(raw))
def validate_record(raw,layout,mapdata):
    check(len(raw)==BLK and zlib.crc32(raw[:-4])==struct.unpack_from('<I',raw,BLK-4)[0] and not any(raw[PREFIX.size:-4]),'record length, padding or CRC')
    magic,ver,slot,gen,cap,base,sectors,first,n,uid,system,root,kernel,desc=PREFIX.unpack_from(raw)
    check(magic==MAGIC and ver==1 and 0<gen<1<<63 and any(uid) and all(any(i) for i in (system,root,kernel)),'uninitialized record')
    check(cap*BLK==layout.size and base*BLK==DATA and sectors==layout.sectors and layout.system(slot,n*BLK)==(first*BLK,n*BLK),'bad geometry')
    check(desc==hashlib.sha256(mapdata).digest() and len(mapdata)==92,'map digest')
    a,b,bytes_,typ,unique,crc=struct.unpack_from('<QQQ16s16sI',mapdata,16)
    check(any(typ) and any(unique) and n*BLK==bytes_ and mapdata==mapping((a,b,typ,unique),layout,slot,bytes_,crc),'not a static system slot')
    return dict(slot=slot,generation=gen,partition_sectors=cap,sector_count=sectors,system_sector=first,system_length=n*BLK,
                store_id=uid.hex(),system_sha256=system.hex(),root_sha256=root.hex(),kernel_sha256=kernel.hex(),crc32=crc)
def crc_file(p):
    crc=0
    with p.open('rb') as f:
        while d:=f.read(4*MIB):crc=zlib.crc32(d,crc)
    return crc
def c_bytes(name,data):
    check(re.fullmatch('[a-z_][a-z0-9_]*',name),'C name')
    rows=[','.join(str(k) for k in data[i:i+24]) for i in range(0,len(data),24)]
    return 'static const uint8_t %s[%d] __attribute__((aligned(8)))={\n    '%(name,len(data))+',\n    '.join(rows)+'\n};\n'
def token(activation_pair,args):
    check(len(activation_pair)==BLK*2 and activation_pair[:BLK]==activation_pair[BLK:] and args and args==args.strip(),'slot token inputs')
    return hashlib.sha256(activation_pair+args.encode('ascii')+b'\0').hexdigest()[:40]

def create_slot(out,system,root,kernel,cmd,slot=0,generation=1,store_id=None):
    check(out.resolve()==out and out.is_relative_to(STORE) and out.is_dir() and not out.stat().st_mode&0o077,'binding must stay private')
    layout=board_layout()
    rawmap=mapping(bind_geometry(),layout,slot,system.stat().st_size,crc_file(system))
    record=slot_record(layout,slot,generation,store_id if store_id is not None else secrets.token_bytes(16),rawmap,system,root,kernel)
    info=validate_record(record,layout,rawmap)
    import bootline
    bootline.require(cmd)
    check(not set(cmd.split())&{'p1_md=1','ufs_write=1','p1_bus=1','p1_bus=2'},'wrong boot profile')
    for t in ('p1_bus=3','p1_md=0','p1_sectors='+str(layout.sectors),'ufs_write=0','ufs=2','var_hfs=ufs_darwin_data'):
        check(cmd.split().count(t)==1,'boot binding '+t)
    check('epoch=' not in cmd and 'p1rtc=' in cmd and 'loader_return_after' not in cmd,'store clock or timeout')
    config='/* Generated for this device and boot slot. Local use only. */\n'
    config+='#define P1_PACKAGE_TOKEN "'+token(record*2,cmd)+'"\n'
    config+=c_bytes('p1_expected_map',rawmap)+c_bytes('p1_expected_record',record)+c_bytes('p1_expected_args',cmd.encode('ascii')+b'\0')
    for key,data in [('slot.map',rawmap),('activation.bin',record*2),('p1-store-config.h',config.encode('ascii'))]:
        with (out/key).open('xb') as f:f.write(data);f.flush();os.fsync(f.fileno())
    return info
