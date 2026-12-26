"""Check the 20F66 preview sink's signatures and non-extrapolating history reader."""
import hashlib,struct,subprocess,re
from camera_abi import T,TEXT,read,symbol_table,stub
from snapshot import ROOT,check
from store_recovery import write_json

def inspect():
    folder=T/'symbolicated/System/Library'
    cm=folder/'PrivateFrameworks/CMCapture.framework/CMCapture'
    names=symbol_table(cm)
    media=symbol_table(folder/'Frameworks/CoreMedia.framework/CoreMedia')
    code=read('09',0x1a1e98f70,0x2f7584)
    check(hashlib.sha256(code).hexdigest()==TEXT,'unexpected CMCapture text')
    addr=names['_OBJC_CLASS_$_BWImageQueueSinkNode']
    def ptr(v):return read('27.dylddata',v,8,True)
    def string(v):return read('09',v,120).split(b'\0',1)[0].decode('ascii')
    ro=ptr(addr+32)&~7
    check(string(ptr(ro+24))=='BWImageQueueSinkNode','wrong sink metadata')
    methods=ptr(ro+32)
    layout,count=struct.unpack('<2I',read('09',methods,8))
    check(layout==0xc000000f and count==31,'different method layout')
    wanted={'renderSampleBuffer:forInput:':(0x1a1eb16e0,'v32@0:8^{opaqueCMSampleBuffer=}16@24'),
            'handleDroppedSample:forInput:':(0x1a215a0e8,'v32@0:8@16@24'),
            'previewPTSDisplayedAtHostTime:allowingExtrapolation:':(0x1a2159bd4,'{?=qiIq}28@0:8Q16B24')}
    enc={}
    for i in range(count):
        p=methods+8+12*i
        _,ts,off=struct.unpack('<3i',read('09',p,12))
        for key,(target,kind) in wanted.items():
            if p+8+off!=target:continue
            check(key not in enc and names['-[BWImageQueueSinkNode '+key+']']==target and
                  string(p+4+ts)==kind,'unexpected preview queue ABI')
            enc[key]=kind
    check(enc.keys()==wanted.keys(),'missing sink method')
    check(stub(0x1a258d190)==media['_FigGetUpTime']==0x1915f7224 and
          stub(0x1a258d388)==media['_FigSimpleMutexLock'] and
          stub(0x1a258d394)==media['_FigSimpleMutexUnlock'],'host time or history mutex changed')
    # The sink compares a stored host time with the query time. It copies
    # that CMTime before testing the extrapolation flag and unlocking.
    lines=subprocess.check_output(['otool','-tvV',cm],text=True)
    need={0x1a2159bf4:'str w3, [sp, #0x14]',0x1a2159bf8:'mov x21, x2',0x1a2159c00:'mov x20, x8',
          0x1a2159c40:'bl 0x1a258d388',0x1a2159cdc:'cmp x25, x21',0x1a2159ce0:'b.ls 0x1a2159d1c',
          0x1a2159d20:'str q0, [x20]',0x1a2159d28:'str x8, [x20, #0x10]',
          0x1a2159d3c:'ldr w8, [sp, #0x14]',0x1a2159d40:'cbz w8, 0x1a2159e14',
          0x1a2159e1c:'bl 0x1a258d394',0x1a1f29da8:'bl 0x1a258d190',0x1a1f29db8:'mov x2, x24',
          0x1a1f29dc0:'bl "_objc_msgSend$previewPTSDisplayedAtHostTime:allowingExtrapolation:"',
          0x1a1ea2e34:'bl "_objc_msgSend$renderSampleBuffer:forInput:"'}
    found={int(v,16):' '.join(s.split()) for v,s in re.findall(r'^([0-9a-f]{16})\s+([^\n]+)',lines,re.M)
           if int(v,16) in need}
    check(found==need,'unexpected sink dispatch or time history code')
    doc=dict(ios='16.5',build='20F66',arch='arm64',text_sha256=TEXT,method_encodings=enc,
             checked_instructions=len(need),host_clock='FigGetUpTime',extrapolation_enabled=False,
             static_only=True,pixels_accessed=False)
    write_json(ROOT/'evidence/p1/camera-queue-abi-20F66.json',doc)
    print('20F66 preview sink',len(enc),'method encodings verified')
    return doc
if __name__=='__main__':inspect()
