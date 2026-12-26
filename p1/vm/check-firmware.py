"""Compare the original VM and a clean DEBUG build before FV compression."""
from pathlib import Path
import argparse, hashlib, json, re, struct

def require(ok, msg):
    if not ok: raise RuntimeError(msg)
def codeview(data):
    pe=struct.unpack_from('<I',data,60)[0]
    require(data[:2]==b'MZ' and data[pe:pe+6]==b'PE\0\0\x64\xaa','PE Machine')
    count=struct.unpack_from('<H',data,pe+6)[0]
    hdr=pe+24
    require(struct.unpack_from('<H',data,hdr)[0]==0x20b,'PE32+ header')
    table=hdr+struct.unpack_from('<H',data,pe+20)[0]
    def position(rva):
        for index in range(count):
            virtual,base,size,off=struct.unpack_from('<4I',data,table+40*index+8)
            if base<=rva<base+size:return off+rva-base
        raise RuntimeError('unmapped RVA')
    debug,n=struct.unpack_from('<II',data,hdr+112+6*8)
    start=position(debug)
    require(n>0 and n%28==0 and start+n<=len(data),'bad debug directory')
    entries=[]
    for p in range(start,start+n,28):
        kind,length,rva,offset=struct.unpack_from('<4I',data,p+12)
        if kind==2:
            require(position(rva)==offset and length>=24 and offset+length<=len(data)
                    and data[offset:offset+4]==b'RSDS','invalid CodeView record')
            entries.append(offset+4)
    require(len(entries)==1,'missing or repeated CodeView')
    return entries[0]
def sha(b):return hashlib.sha256(b).hexdigest()
def compare(label,mode):
    v=Path('/home/k20build/k20-xnu-p1')
    roots=[r/'mu/Build/raphaelPkg'/(mode+'_CLANGPDB') for r in (v,v/('independent-'+label)/'k20-xnu-p1')]
    a,b=[{f.name:f for f in (r/'AARCH64').glob('*.efi')} for r in roots]
    require(set(a)==set(b) and len(a)>=40 and 'PcdDxe.efi' in a,'module inventory')
    for key in a:
        if key!='PcdDxe.efi':require(a[key].read_bytes()==b[key].read_bytes(),'changed '+key)
    x,y=[r['PcdDxe.efi'].read_bytes() for r in (a,b)]
    off=codeview(x)
    require(off==codeview(y) and x[:off]==y[:off] and x[off+16:]==y[off+16:],'PCD code or data changed')
    fv,rebuilt=[(r/'FV/FVMAIN.Fv').read_bytes() for r in roots]
    start=fv.find(x)
    require(start>=0 and fv.count(x)==1 and rebuilt.find(y)==start,'missing PCD module')
    loc=start+off
    require(fv[:loc]==rebuilt[:loc] and fv[loc+16:]==rebuilt[loc+16:],'firmware differs outside debug UUID')
    print(json.dumps(dict(mode=mode,label=label,modules=len(a),uncompressed_bytes=len(fv),
          reference_sha256=sha(fv),rebuilt_sha256=sha(rebuilt),
          fd_sha256=[sha((r/'FV/SILICIUM_UEFI.fd').read_bytes()) for r in roots],
          uncompressed_differing_bytes=sum(i!=j for i,j in zip(fv,rebuilt)),
          only_permitted_difference='PcdDxe.efi PE CodeView RSDS GUID',guid_start=loc,
          guid_bytes=16,equal_elsewhere=True,device_access=False)))
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('label');p.add_argument('mode',choices=['DEBUG','RELEASE'])
    a=p.parse_args();require(re.fullmatch('[a-zA-Z0-9_-]{1,24}',a.label),'label')
    compare(a.label,a.mode)
