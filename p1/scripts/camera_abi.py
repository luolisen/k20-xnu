"""Verify the focus metadata path against the staged arm64 20F66 cache.

Only the offline reader uses virtual addresses. The phone resolves exported
keys by name. No offsets, system binaries, logs or images go into the report.
"""
from pathlib import Path
import hashlib,json,re,struct,subprocess
from pack_ram import P
from snapshot import ROOT,check
from store_recovery import write_json
from ios_images import digest

T=P/'out/analysis/20F66'
DSC=Path('/Volumes/K20P1Build/build/sysimage/20F66__iPhone10,3_6/dyld_shared_cache_arm64')
TEXT='cec888b052108bb06a2f987ab74facd308ad058d91e0fed75735ebeab1f313a1'

def read(member,addr,length,pointer=False):
    with Path(str(DSC)+'.'+member).open('rb') as f:
        header=f.read(4096)
        check(header.startswith(b'dyld_v1') and b'arm64' in header[:16],'wrong cache architecture')
        base,n=struct.unpack_from('<II',header,312)
        check(0<n<32 and base+n*56<=len(header),'cache mapping layout')
        for i in range(n):
            vm,size,pos,slide,slength,*_=struct.unpack_from('<6Q2I',header,base+i*56)
            if not vm<=addr<=addr+length<=vm+size:continue
            f.seek(pos+addr-vm);raw=f.read(length)
            check(len(raw)==length,'short subcache')
            if not pointer:return raw
            check(length==8 and slength>=40,'need a slide-info pointer')
            f.seek(slide); version,_,_,_,_,_,mask,add=struct.unpack('<6I2Q',f.read(40))
            check(version==2 and mask and not add,'unexpected slide info')
            return struct.unpack('<Q',raw)[0]&~mask
    raise RuntimeError('address not in subcache '+member)

def symbol_table(image):
    rows=subprocess.check_output(['nm','-n',image],text=True).splitlines()
    return {entry[2]:int(entry[0],16) for row in rows if len(entry:=row.split(None,2))==3
            and re.fullmatch('[0-9a-f]{16}',entry[0])}

def stub(address):
    # The shared cache's branch islands contain ADRP, ADD, BR on x16.
    page,add,jump=struct.unpack('<3I',read('10',address,12))
    check(page&0x9f00001f==0x90000010 and add&0xffc003ff==0x91000210 and jump==0xd61f0200,'branch island')
    hi=((page>>5)&0x7ffff)*4+((page>>29)&3)
    if hi&(1<<20):hi-=1<<21
    return (address&~4095)+hi*4096+((add>>10)&4095)

def verify(t=T):
    bundle=t/'symbolicated/System/Library'
    cm=bundle/'PrivateFrameworks/CMCapture.framework/CMCapture'
    core=bundle/'PrivateFrameworks/CMCaptureCore.framework/CMCaptureCore'
    cf=bundle/'Frameworks/CoreFoundation.framework/CoreFoundation'
    original=t/'dsc/System/Library/PrivateFrameworks/CMCapture.framework/CMCapture'
    code=read('09',0x1a1e98f70,0x2f7584)
    check(hashlib.sha256(code).hexdigest()==TEXT,'CMCapture __text changed')
    # A local-symbol export has a different link-edit table. Check the full
    # text range against both independent exports and the installed input.
    for img in (cm,original):
        blocks=subprocess.check_output(['otool','-l',img],text=True)
        m=re.search(r'sectname __text\s+segname __TEXT\s+addr (0x\w+)\s+size (0x\w+)\s+offset (\d+)',blocks)
        check(m and int(m[1],16)==0x1a1e98f70 and int(m[2],16)==len(code),'wrong text mapping')
        with img.open('rb') as f:
            f.seek(int(m[3]));check(f.read(len(code))==code,'exported code differs from cache')
    names=symbol_table(cm);keys=symbol_table(core);foundation=symbol_table(cf)
    media=symbol_table(bundle/'Frameworks/CoreMedia.framework/CoreMedia')
    ingress='-[BWFigVideoCaptureDevice setFocusModeAutoWithRect:restrictToRect:continuous:smooth:rangeRestrictionNear:rangeRestrictionFar:isFocusRectInOverscanSpace:]'
    check(names[ingress]==0x1a214bdd8,'unexpected focus ingress')
    check(names['_captureStreamListener']==0x1a2087e5c and
          names['-[BWFigCaptureStream registerForNotification:listener:callback:]']==0x1a1f1cf58,
          'legacy stream listener changed')
    stream_key='kFigCaptureStreamNotification_AFOperationCompleted'
    check(read('27.dylddata',0x1dae16f88,8,True)==keys['_'+stream_key],'stream notification changed')
    notifications=[]
    for i,verb in enumerate(('Start','Complete','Cancel')):
        event='Did'+verb+'FocusOperation'
        addr=names['_kFigAutofocusSampleBufferProcessorNotification_'+event]
        obj=read('27.dylddata',addr,8,True)
        device=names['_BWFigVideoCaptureDevice'+event+'Notification']
        check(obj==read('27.dylddata',device,8,True),'different notification name')
        base=read('27.dylddata',obj+16,8,True)
        count=struct.unpack('<Q',read('27.dylddata',obj+24,8))[0]
        check(count==len(event) and read('09',base,count+1)==event.encode()+b'\0','unexpected focus notification')
        notifications.append(event)
    for k,addr in [('AddListener',0x1a258c68c),('GetDefaultLocalCenter',0x1a258c6a4),('PostNotification',0x1a258c6b0)]:
        check(stub(addr)==media['_CMNotificationCenter'+k],'notification API mismatch')
    for symbol,at in [('_FigImageControl_Focus',0x1a1ee0a84),('_getFocusPeakSums',0x1a1ea4d48),
            ('_doAutofocusNow',0x1a20a038c),('_kFigAutofocusSampleBufferProcessorNotification_DidCompleteFocusOperation',0x1d7bb36c8)]:
        check(names[symbol]==at,'symbol moved '+symbol)
    metadata={'AFStatus':0x938,'AFStable':0x930,'FocusingMethod':0xb78,'FocusPeakSumArray':0xb58,'AFLocked':0x928}
    for k,off in metadata.items():
        check(read('27.dylddata',0x1dae16000+off,8,True)==keys['_kFigCaptureStreamMetadata_'+k],'wrong reference '+k)
    for name,at in [('CFArrayGetCount',0x1a258beb8),('CFArrayGetValueAtIndex',0x1a258bedc),
                    ('CFDictionaryGetValue',0x1a258c020),('CFNumberGetValue',0x1a258c0ec)]:
        check(stub(at)==foundation['_'+name],'unexpected call '+name)
    # Verify the relevant branches, slots and conversion widths in pinned
    # 20F66. Absence of the array or either number skips completion handling.
    text=subprocess.check_output(['otool','-tvV',cm],text=True)
    ins={int(k,16):' '.join(v.split()) for k,v in re.findall(r'^([0-9a-f]{16})\s+([^\n]+)',text,re.M)}
    for at,want in {
        0x1a1ee104c:'ldr x8, [x8, #0x938]',0x1a1ee1060:'ldr x8, [x8, #0x930]',
        0x1a1ee10c8:'ldr x8, [x8, #0xb58]',0x1a1ee10d8:'cbz x0, 0x1a1ee1710',
        0x1a1ee1164:'cbz x20, 0x1a1ee1710',0x1a1ee1168:'cbz x21, 0x1a1ee1710',
        0x1a1ee117c:'mov w1, #0x9',0x1a1ee118c:'mov w1, #0x9',
        0x1a1ee11d0:'cmp w8, #0x2',0x1a1ee11d4:'b.eq 0x1a1ee1290',
        0x1a1ee1254:'strb wzr, [x24, #0x51]',0x1a1ee1270:'ldr x1, [x8, #0x6c8]',
        0x1a20a03a0:'ldrb w8, [x0, #0x51]',0x1a20a03a4:'cbnz w8, 0x1a20a03fc',
        0x1a1ea4d84:'cmp w0, #0x10',0x1a1ea4d9c:'mov w1, #0x4',
        0x1a1f4a2d8:'bl 0x1a258c6a4',0x1a1f4a2e4:'add x2, x2, #0xf1c',
        0x1a1f4a2f0:'mov w5, #0x0',0x1a1f4a2f4:'bl 0x1a258c68c',
        0x1a214be38:'stp d0, d1, [sp, #0x28]',0x1a214be3c:'stp d2, d3, [sp, #0x38]',
        0x1a214be48:'stp s4, s5, [sp, #0x50]',0x1a214be60:'mov w0, #0x0',
        # On a legacy stream the processor skips status-based completion
        # and subscribes to the *stream* notification on the derived object.
        0x1a1ee1020:'ldr w8, [x22, #0x28c]',0x1a1ee1024:'cbz w8, 0x1a1ee1714',
        0x1a1f562e8:'ldr w8, [x20, #0x28c]',0x1a1f562ec:'cbnz w8, 0x1a1f56314',
        0x1a1f562f8:'ldr x8, [x8, #0xf88]',0x1a1f56308:'add x4, x4, #0xe5c',
        0x1a1f1cf7c:'ldr x4, [x22, #0x8]',0x1a1f1cf9c:'b 0x1a258c68c',
        0x1a2087ea0:'ldr x8, [x8, #0xf88]',0x1a2087eb4:'cbz x21, 0x1a2087ec0',
        0x1a2087f24:'ldr w8, [x19, #0x1de8]',0x1a2087f2c:'b.lt 0x1a2087f50',
        0x1a2087f4c:'bl 0x1a258c6b0',0x1a2087f5c:'strb wzr, [x19, #0x51]',
    }.items():check(ins.get(at)==want,'unexpected 20F66 focus instruction')
    doc=dict(ios='16.5',build='20F66',arch='arm64',text_bytes=len(code),text_sha256=TEXT,
             matched_original_and_symbolicated_exports=True,required_numeric_fields=['AFStatus','AFStable'],
             required_peak_array='FocusPeakSumArray',max_read_values=16,peak_bits=64,scan_value=2,
             completion_notification='DidCompleteFocusOperation',static_only=True,
             observed_api_names=notifications,focus_ingress=ingress,legacy_completion_key=stream_key,
             legacy_accepts_null_payload=True,legacy_sender='derived capture stream',
             source_cache={i:digest(Path(str(DSC)+'.'+i)) for i in ('09','10','27.dylddata')},
             extracted_symbols_sha256=digest(t/'cache/dyld_shared_cache_arm64.symbols'))
    if (t/'CMCapture.rea.json').is_file():
        report=json.loads((t/'CMCapture.rea.json').read_text())
        check(report['subject']['digest']['sha256']==digest(original),'inspection target differs')
        doc['mach_o_inventory']=report['evidence_id']
    return doc
if __name__=='__main__':
    doc=verify()
    write_json(ROOT/'evidence/p1/camera-abi-20F66.json',doc)
    print('20F66 camera metadata and completion path verified',doc['text_bytes'])
