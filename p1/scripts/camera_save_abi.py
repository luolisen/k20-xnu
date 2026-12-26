"""Check the actual 20F66 CameraUI controls, graph and PhotosFormats preference.
Only offline cache reads use addresses. The phone resolves selectors by name.
"""
import hashlib,struct
from camera_abi import T,read,symbol_table
from snapshot import check
METHODS={
'CAMViewfinderViewController changeToMode:device:animated:':(0x1cdcf6834,648,'373f811844a68eeb7384819f64720877077266f9086c9c1aec23d3d0f1f23f15'),
'CAMViewfinderViewController isRecording':(0x1cdcf6b2c,84,'3da029580a1cbc34dc65803c44a2890f7944b62f276bbcc202d317ba79289e5e'),
'CAMViewfinderViewController stopRecording':(0x1cdcf6d64,120,'b507944ce592a7e1f86bd69c38d9af4de1325e93c9496f88f4d8637900e1491b'),
'CAMViewfinderViewController startRecording':(0x1cdcf6c38,300,'e2e192bcc61d1d067ece994429d7e7666c002bc6a7d72ff4788014e8aba19c88'),
'CAMViewfinderViewController currentCaptureMode':(0x1cdcf6748,8,'6e197ea03f6c45aa72d1810dd3843d5c549af8665526db04f5d01db58fecefc3'),
'CAMCaptureGraphConfiguration isCaptureMirrored':(0x1cdda50e8,8,'895e04cd226fcf40eb6588ffca0bc980a39c6b9e5e3aff8d9bf0ebcad2430188'),
'CAMCaptureGraphConfiguration photoEncodingBehavior':(0x1cdc4c940,8,'989bb1a041c93e09fa2954014eaba1a46b19128664c6bbb210694e0989f09532'),
'CAMCaptureGraphConfiguration videoEncodingBehavior':(0x1cdc4c4dc,8,'d598436bff3a9dd6f386d52e9d196b4b622d920d9df2d4b374773cddd2c4c4b8'),
'CAMViewfinderViewController _currentGraphConfiguration':(0x1cdc49ae4,16,'c9cd80d039ba01c1736d1cc938a390e3b5ed87004e61a574c215abf28816c8f9'),
'CAMUserPreferences usingMostCompatibleEncoding':(0x1cdccfc1c,36,'1c12a11fb2d854e30c3f4d769aeedb43c8e0b55ea584465275e8fd7e06963538')}
def verify():
    lib=T/'symbolicated/System/Library/PrivateFrameworks'
    ui=symbol_table(lib/'CameraUI.framework/CameraUI')
    pf=symbol_table(lib/'PhotosFormats.framework/PhotosFormats')
    for name,(addr,n,sha) in METHODS.items():
        check(ui['-['+name+']']==addr and hashlib.sha256(read('23',addr,n)).hexdigest()==sha,'changed '+name)
    check(ui['-[CAMViewfinderViewController currentCaptureDevice]']==0x1cdcf674c and
          pf['+[PFMediaCapabilities(UserPreference) newFormatsConfiguration]']==0x1a0db914c and
          hashlib.sha256(read('09',0x1a0db914c,64)).hexdigest()=='90e276fd6b3bb981d9d45149fb44e66a6e3553a9429e0d25db5b2d54eeac5b0c',
          'changed format selection')
    data='27.dylddata'
    check(read(data,pf['_CAMUserPreferenceCaptureEncodingBehavior'],8,True)==0x1d797a878,'wrong encoding key')
    for obj,want in ((0x1d797a878,b'CAMUserPreferenceCaptureEncodingBehavior'),(0x1d797c758,b'com.apple.camera')):
        addr=read(data,obj+16,8,True)
        check(struct.unpack('<Q',read(data,obj+24,8))[0]==len(want) and
              read('09',addr,len(want)+1)==want+b'\0','different preferences domain or key')
    return len(METHODS)
if __name__=='__main__':print('20F66 graph methods',verify())
