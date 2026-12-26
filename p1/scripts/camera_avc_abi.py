"""Bind the local 20F66 VT encoder interface to the actual cache, not guessed slots."""
import hashlib,struct,subprocess
from camera_abi import T,read,symbol_table
from snapshot import check,ROOT
from pack_ram import P
from ios_images import digest
COMMIT='1bca62311e447fd9c39fc93de2c4b96cd5ce971c'
def verify():
    src=P/'src/openh264'
    check(subprocess.check_output(['git','-C',src,'rev-parse','HEAD']).decode().strip()==COMMIT and
          digest(ROOT/'p1/licenses/OpenH264-2.7.0.txt')==digest(src/'LICENSE')==
          'dd5c1c9668512530fa5a96e4c29ac4033d70a7eeb0eed7a42fddb6dd794ebdbb','different AVC source or license')
    for name in ['codec_api.h','codec_app_def.h','codec_def.h','codec_ver.h']:
        loc='codec/api/wels/'+name
        check((src/loc).read_bytes()==subprocess.check_output(['git','-C',src,'show',COMMIT+':'+loc]),'different '+name)
    d=P/'out/avc/ios'
    subprocess.run(['shasum','-a','256','-c','SHA256SUMS'],cwd=d,check=True,stdout=subprocess.DEVNULL)
    vt=symbol_table(T/'symbolicated/System/Library/Frameworks/VideoToolbox.framework/VideoToolbox')
    code=[(0x194f73b50,0xab4,'f1cec1edcc1bccaf4b096b34f2528730112fc054fb26a6e5cf9435ecf2bf783e'),
          (0x194f746e0,0x550,'3e11f23f9d4400f90d8798fab9de4beb69cb4e061a123f9d4be29c1fdbeebb90'),
          (0x194ecf470,0x450,'281be7854aa7b794fe85d52416cd610e41ee5ac9ebfec82282a21068c86b272d'),
          (0x194caecdc,0x248,'346f25e5b9a7e8104a3b98d16b1cd286d30ad5ad86c44ffb22f5903b0793d8a6'),
          (0x194eb3870,0x60,'e4c5ca2c8353083ac19673a67f4fa1c737aac267ea101495f6d0431d5058ae32')]
    for pc,n,sha in code:check(hashlib.sha256(read('07',pc,n)).hexdigest()==sha,'different encoder code '+hex(pc))
    for sym,addr in [('VTVideoEncoderGetClassID',0x194ca9750),('VTEncoderSessionSetPixelBufferAttributes',0x194cadbc0),
                     ('VTEncoderSessionEmitEncodedFrame',0x194caecdc),('VTRegisterVideoEncoderWithInfo',0x194eb3870)]:
        check(vt['_'+sym]==addr,'different VT export '+sym)
    class_table=['Invalidate','Finalize','CopyDebugDescription','CopyProperty','SetProperty']
    methods=['StartSession','EncodeFrame','CompleteFrames','CopySupportedPropertyDictionary']
    obj=vt['_kTestIPBVideoEncoder_VTable']
    slots=[0,vt['_kTestIPBVideoEncoder_BaseClass'],vt['_kTestIPBVideoEncoder_VideoEncoderClass'],1,0x258,0,
           *class_table,0,0,0,3,*methods,*([0]*8)]
    for i,key in enumerate(slots):
        addr=key if isinstance(key,int) else vt['_TestIPBVideoEncoder_'+key]
        check(read('27.dylddata',obj+8*i,8,True)==addr,'different VT encoder slot '+str(i))
    return len(slots),len(code)
if __name__=='__main__':print('20F66 encoder slots, code ranges',verify())
