"""Verify 20F66 mirror preference and measure the local approved Photos view.
Publish regional counts and colour statistics only. No photo metadata or image.
"""
import hashlib,json,statistics,struct
from camera_abi import read,T,symbol_table
from camera_reference import rgb
from snapshot import ROOT,PRIVATE,check
from ios_images import digest
from store_recovery import write_json

RUN='20261220T115013Z'
SCREEN=PRIVATE/'runs'/RUN/'screen-user-120115070555.png'
KEY='CAMUserPreferenceMirrorFrontCameraCaptures'
BOXES={'background':(200,489,888,610),'bright_face':(302,1157,423,1244),
       'forehead':(418,924,534,992),'thumb':(360,1480,403,1604),
       'garment':(98,1540,239,1714),'photo':(4,454,1076,1884)}
def preference():
    hashes={}
    for address,n,want in [
            (0x1cdce321c,576,'45780583c8473aabf53355ee5d1a305962d657dc68e94aace3c58d9b8287ac09'),
            (0x1cdce31dc,64,'16308fbdbfca06f28e5aef11d1baf5cd9d6eea1b896e00eebb5e53c1de3806e1'),
            (0x1cdc54e78,24,'e208c0595be285f49e58d971f5a1abed24f2ab130e3d06cdbe6d351506471f5d'),
            (0x1cdd0d1ac,12,'895549722b896d46d7d608b6c5c6a623c93992f032c252d9b089ed4c15ac985b'),
            (0x1cdc592bc,48,'69befc3c4588fba572e9d3c7df85080d84728b701b02b9e6cdbe937be64f9adf'),(0x1cdccd5dc,32,'776c275645997f58ca37d7d59988786d67fe7953a57321a20ee009edc90daede'),
            (0x1cdccf9f0,92,'0f195aa66092de8b7c87aee32932cb44b007cebb3410c5dd24b4ffdc4ce7d3b9'),
            (0x1cdcd051c,8,'0e6de766d449fe554507239b6a7ad2c85106a33b67dea05075aa7cbb025dafb1')]:
        got=hashlib.sha256(read('23',address,n)).hexdigest()
        check(got==want,'unexpected CameraUI implementation')
        hashes[hex(address)]=got
    names=symbol_table(T/'symbolicated/System/Library/PrivateFrameworks/CameraUI.framework/CameraUI')
    check(names['-[CAMViewfinderViewController pressShutterButtonWithTouchUpDelay:]']==0x1cdce321c and
          names['-[CAMViewfinderViewController simulateImageWellTap]']==0x1cdce31dc and
          names['-[CAMViewfinderViewController _currentMode]']==0x1cdc592bc and
          names['-[CAMModeAndDeviceCommand _isStillImageMode:]']==0x1cdc54e78 and
          names['-[CAMImagePickerCameraViewController _captureModeForImagePickerCameraCaptureMode:]']==0x1cdd0d1ac,
          'unexpected shutter, photo mode or image well')
    check(names['-[CAMUserPreferences shouldMirrorFrontCameraCaptures]']==0x1cdcd051c and
        names['-[CAMUserPreferences mirrorCameraCapturesForDevicePosition:mode:]']==0x1cdccf9f0,
        'unexpected preferences or device gating')
    # 20F66 readPreferences: adrp/add x2, CFString at 0x1da779080.
    key=read('27.dylddata',0x1da779090,8,True)
    length=struct.unpack('<Q',read('27.dylddata',0x1da779098,8))[0]
    check(length==len(KEY) and read('23',key,length+1)==KEY.encode()+b'\0','different key')
    bundle=__import__('pathlib').Path('/Volumes/K20P1Build/build/sysimage/rootfs/System/Library/PreferenceBundles/CameraSettings.bundle/CameraSettings')
    raw=bundle.read_bytes()
    check(all(k+b'\0' in raw for k in (KEY.encode(),b'com.apple.camera',b'isMirroredFrontCapturesSupported',
          b'isMirroredFrontVideosSupported',b'MIRROR_FRONT_PHOTOS',b'MIRROR_FRONT_CAPTURES')),'unexpected Settings')
    return dict(build='20F66',domain='com.apple.camera',key=KEY,checks_mode_support=True,
                methods_sha256=hashes,settings_sha256=digest(bundle),hardware_effect_verified=False)

def measure(data,box):
    x0,y0,x1,y1=box
    check(len(data)==1080*2340*3 and 0<=x0<x1<=1080 and 450<=y0<y1<=1889,'invalid region')
    vals=[tuple(data[i:i+3]) for y in range(y0,y1,2) for i in range((1080*y+x0)*3,(1080*y+x1)*3,6)]
    return dict(box=box,n=len(vals),median_rgb=[statistics.median(a) for a in zip(*vals)],
       median_magenta_minus_green=statistics.median((r+b)*.5-g for r,g,b in vals),
       any_at_least_254_pct=round(100*sum(max(v)>=254 for v in vals)/len(vals),2),
       all_at_least_250_pct=round(100*sum(min(v)>=250 for v in vals)/len(vals),2))
def gather():
    check(SCREEN.resolve()==SCREEN and SCREEN.is_file() and not SCREEN.stat().st_mode&0o077,'private input')
    file=PRIVATE/'observations/150/photos-view.json'
    doc=dict(sha256=digest(SCREEN),file=SCREEN.name)
    if file.exists():check(json.loads(file.read_bytes())==doc,'changed photo view')
    else:write_json(file,doc)
    data=rgb(SCREEN,1080,2340)
    out=dict(trial=150,run=RUN,mirror=preference(),manual_view='Photos, front selfie, user confirmed right hand at image left',
        reference='https://support.apple.com/zh-cn/guide/iphone/iph1b88429a6/ios',
        method='Every second column and row in the visible Photos raster. 8-bit RGB, median of (R+B)/2 minus G.',
        regions={name:measure(data,box) for name,box in BOXES.items()},
        limits=['Display raster only. No RAW clipping, illumination, skin tone reference or exact white point inferred.',
                'No recording retention or automatic mirror test inferred.'])
    write_json(ROOT/'evidence/p1/front-photo-150.json',out)
    return out
if __name__=='__main__':
    d=gather();print(d['mirror']['key'],{k:v['all_at_least_250_pct'] for k,v in d['regions'].items()})
