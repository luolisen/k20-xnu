"""Convert this handset's Ofilm IMX586 and Sunny S5K3T2 V1.3.1 tables.
No calibration from another device, no registers and no persistent writes.
The v1 fields below are checked against this exact binary and CamX schemas.
"""
import ast, hashlib, json, math, os, re, struct, subprocess, sys
from pathlib import Path
from xml.etree import ElementTree as ET
from snapshot import check,ROOT
from pack_ram import P,S
from store_recovery import write_json

REPO='comprehensive9/vendor_qcom_proprietary'
REV='36fc163a534963a5b3af52186af5efcc63401ad2'
XSDS={'cc_1_3_0.xsd':'b749dfac7dbdc20c11740720bc6dd8f1f493e8ae',
      'lsc_3_4_0.xsd':'8405174aa238cba12459119d7a9e40c5a1a7b069'}
CAM='camera/com.qti.tuned.raphael_ofilm_imx586.bin'
SHA='7de77ff28faa4db6f1693c206be63d78e6e3323f49d6bfdcccc88c0832ea11e5'
TARGET='camera-imx586.isp'
FRONT_CAM='camera/com.qti.tuned.raphael_sunny_s5k3t2.bin'
FRONT_SHA='c079ab60394487796902e88c55867d5ea9cfed658b6ff55c57fd555697a5c214'
FRONT_TARGET='camera-s5k3t2.isp'
FRONT_OUTPUT='941be695a10541f9283e0dbf8e9167d226feb48f2a7cf399381c4d565cc63e8a'
def schema(name,region,fields,lengths):
    rel='chi-cdk/api/chromatix/XSD/isp/'+name
    src=P/'src/camx-ref'/REV/rel
    check(src.resolve()==src and name in XSDS,'CamX reference')
    if src.exists():data=src.read_bytes()
    else:data=subprocess.check_output(['curl','-fsSL','--max-time','55','--retry','2',f'https://raw.githubusercontent.com/{REPO}/{REV}/{rel}'])
    check(hashlib.sha1(('blob %d\0'%len(data)).encode()+data).hexdigest()==XSDS[name],'CamX schema mismatched')
    if not src.exists():
        src.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        with src.open('xb') as f:f.write(data)
    root=ET.fromstring(data)
    types=[n for n in root if n.get('name')==region]
    check(len(types)==1,'unknown CamX region')
    seq=types[0].find('{*}sequence')
    check(seq is not None and [item.get('name') for item in seq if item.tag.endswith('}element')]==fields,
          'CamX region field order')
    check([int(n.get('value')) for n in types[0].iter() if n.tag.endswith('}length')]==lengths,'CamX region layout')

def table(b):
    check(b.startswith(b'QTI Chromatix Header\0') and b[40:76]==b'Parameter Parser V1.3.1 (1807311300)' and
          struct.unpack_from('<I',b,28)[0]==len(b) and struct.unpack_from('<II',b,152)==(160,3),'V1 tuning header')
    sections=[struct.unpack_from('<QQQ',b,160+i*24) for i in range(3)]
    last=232
    for j,(ident,off,size) in enumerate(sections):
        check(ident==j and off==last and size<=len(b)-off,'invalid tuning section')
        last+=size
    (_,a,n),(_,p,total),(_,m,k)=sections
    check(last==len(b) and n%72==k%24==0,'V1 section length')
    modes={}
    for off in range(m,m+k,24):
        i,selector,block,parent=struct.unpack_from('<QIIQ',b,off)
        check(i not in modes,'duplicate mode');modes[i]=(selector,block,parent)
    syms={};at=0
    for off in range(a,a+n,72):
        i,name,kind,mode,start,length=struct.unpack_from('<Q32s4Q',b,off)
        label,sep,pad=name.partition(b'\0')
        check(i and i not in syms and 0<len(label)<=32 and all(32<=v<127 for v in label)
              and not any(pad) and start==at and 0<=length<=total-start,'V1 symbol layout')
        syms[i]=(label.decode(),kind,mode,memoryview(b)[p+start:p+start+length]);at+=length
    check(at==total,'V1 incomplete pool')
    return syms,modes

def decode(b):
    front=hashlib.sha256(b).hexdigest()==FRONT_SHA
    sym,modes=table(b)
    def base(name,block,size):
        found=[v for (label,kind,mode,v) in sym.values() if label==name and modes.get(mode)==(0,block,0)]
        check(len(found)==1 and len(found[0])==size and struct.unpack_from('<Q',found[0])[0] in (1,2),'default mode '+name)
        return found[0]
    def value(i,name,size):
        check(i in sym,'missing tuning reference')
        label,kind,mode,v=sym[i]
        check(label==name and kind==0 and mode==0xffffffff and len(v)==size,'unexpected node '+name)
        return v
    def u64(v,o):return struct.unpack_from('<Q',v,o)[0]
    def scalar(v,o):
        x,pad=struct.unpack_from('<fI',v,o)
        check(math.isfinite(x) and not pad,'nonfinite or misaligned trigger')
        return x
    def load_tree(prefix,node,terminal,stride):
        def child(v,offset,name,width):
            count,ref=struct.unpack_from('<QQ',v,offset)
            check(1<=count<=8,'tuning child count')
            return count,value(ref,'mod_'+prefix+'_'+name+'_data',width*count)
        if prefix=='lsc34':
            count,node=child(node,128,'lens_position',32)
            check(count==1,'unexpected focus-dependent shading')
        count,node=child(node,len(node)-16,'drc_gain',32)
        check(count==1,'multiple dynamic range branches')
        count,node=child(node,16,'hdr_aec',64)
        check(count==1,'multiple HDR branches')
        count,led=child(node,48,'led_idx',24)
        check(u64(led,0)==0 and sum(u64(led,i*24)==0 for i in range(count))==1,'ambiguous no-flash branch')
        lights,ae=child(led,8,'aec',48);check(lights<=6,'too many light ranges')
        tree=[]
        for j in range(lights):
            lo=scalar(ae,j*48);hi=scalar(ae,j*48+8)
            check(0<lo<=hi and (not tree or tree[-1][1]<=lo),'light trigger order')
            n,rows=child(ae,j*48+32,'cct',stride)
            bands=[]
            for k in range(n):
                row=rows[k*stride:(k+1)*stride]
                start,end=scalar(row,0),scalar(row,8)
                check(0<start<=end and (not bands or bands[-1][1]<=start),'CCT range')
                bands.append((start,end,terminal(row)))
            tree.append((lo,hi,bands))
        return tree
    def matrix(row):
        vals=struct.unpack_from('<9f',row,16)
        # Sunny's original blue rows include sums of 0.9900 and 1.0111.
        # Preserve the coefficients exactly, including the deviation from 1.
        check(not any(row[52:]) and all(math.isfinite(x) and abs(x)<=4 for x in vals)
              and all(abs(sum(vals[i:i+3])-1)<(0.012 if front and i==6 else 0.001)
                      for i in (0,3,6)),'CC13 nonzero offsets or matrix')
        return vals
    def shading(row):
        gains=[]
        for i in range(4):
            plane=struct.unpack_from('<221fI',row,16+888*i)
            check(plane[-1]==0 and all(0.5<=x<=8 for x in plane[:-1]) and 0.8<=plane[110]<=1.3,'LSC34 grid values')
            gains.extend(plane[:-1])
        return gains
    ccm=load_tree('cc13',base('cc13_ipe',3,144),matrix,72)
    lsc=load_tree('lsc34',base('lsc34_ife',2,160),shading,3568)
    # Use the existing renderer reference-light convention. The tuning binary
    # supplies the ratios, not measured temperatures. Do not sort or relabel.
    astmod=ast.parse((S/'tools/camtuning.py').read_text())
    values=[ast.literal_eval(n.value) for n in astmod.body if isinstance(n,ast.Assign) and
            isinstance(n.targets[0],ast.Name) and n.targets[0].id=='REFERENCE_CCTS']
    check(len(values)==1 and len(values[0])==10,'reference-light convention')
    wb=base('refPtV1',5,288)
    rg_bg=[(scalar(wb,o),scalar(wb,o+8)) for o in range(48,288,16)]
    # isp_awb projects onto each segment in two dimensions. The front
    # B/G trajectory bends back at references 4..6; sorting would change it.
    rises=[i for i,((r0,g0),(r1,g1)) in enumerate(zip(rg_bg,rg_bg[1:10])) if g1>g0]
    check(all(.1<r<3 and .1<g<3 for r,g in rg_bg[:10]) and not any(r or g for r,g in rg_bg[10:])
          and all(r0<r1 and g0!=g1 for (r0,g0),(r1,g1) in zip(rg_bg,rg_bg[1:10]))
          and rises==([4,5] if front else []),'white balance reference order')
    blob=bytearray(b'RWCISP02')
    for tree in (ccm,lsc):
        blob+=struct.pack('<I',len(tree))
        for lo,hi,bands in tree:
            blob+=struct.pack('<2fI',lo,hi,len(bands))
            for a,c,vals in bands:blob+=struct.pack('<2f%df'%len(vals),a,c,*vals)
    blob+=struct.pack('<I',10)
    for (r,g),c in zip(rg_bg[:10],values[0]):blob+=struct.pack('<3f',r,g,c)
    return bytes(blob),dict(symbols=len(sym),modes=len(modes),ccm_cct_counts=[len(t[2]) for t in ccm],
            lsc_cct_counts=[len(t[2]) for t in lsc],grid=[17,13],awb_points=10,cct_mapping='pinned camtuning.py REFERENCE_CCTS')

def build(*,front=False):
    schema('cc_1_3_0.xsd','cc13_rgn_dataType',['c_tab','k_tab'],[9,3])
    schema('lsc_3_4_0.xsd','lsc34_rgn_dataType',[k+'_gain_tab' for k in ('r','gr','gb','b')],[221]*4)
    cam,sha,key=(FRONT_CAM,FRONT_SHA,'frontMain') if front else (CAM,SHA,'rearMain')
    d=P/'private/vendor';f=d/cam
    check(f.resolve()==f and json.loads((ROOT/'evidence/p1/board-facts.json').read_text())[key]==
          f.name.replace('.tuned.','.sensormodule.'),'unverified '+key+' module')
    b=f.read_bytes();manifest=json.loads((d/'manifest.json').read_text())[cam]
    check(len(b)==manifest['size'] and hashlib.sha256(b).hexdigest()==manifest['sha256']==sha,'wrong tuning input')
    blob,facts=decode(b)
    facts.update(input_sha256=sha,reference_revision=REV,reference_repo=REPO,xsd_blobs=XSDS,
                 output_bytes=len(blob),output_sha256=hashlib.sha256(blob).hexdigest())
    if front:check(facts['output_sha256']==FRONT_OUTPUT,'unexpected S5K3T2 table')
    return blob,facts

def stage(path,*,front=False):
    blob,facts=build(front=front)
    target=path/(FRONT_TARGET if front else TARGET)
    check(path.resolve()==path and path.is_dir() and not target.is_symlink(),'camera firmware path')
    with target.open('xb') as f:f.write(blob)
    target.chmod(0o644)
    check(target.read_bytes()==blob,'ISP table copy')
    write_json(ROOT/'evidence/p1'/('front-tuning-inputs.json' if front else 'rear-tuning-inputs.json'),facts)
    return facts
if __name__=='__main__':
    os.umask(0o077)
    print(stage(Path(sys.argv[1]).absolute()) if len(sys.argv)>1 else build()[1])
