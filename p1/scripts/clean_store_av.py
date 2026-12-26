"""Rebuild the rear camera, AVC, primary audio, UI and Wi-Fi helpers in isolation.
Use a previously validated payload as the byte reference. No USB or phone access.
"""
import argparse,hashlib,os,shutil,subprocess,tempfile
from pathlib import Path
from clean_kernel import series,BASE,candidate_input
from store_camera import MEDIA,SB,AUDIO,DEFAULTS,LICENSE,validate
from snapshot import ROOT,check
from store_recovery import write_json
from store_root import U,matches_image
from ios_images import verified,digest
from pack_ram import P,S
from camera_avc_abi import COMMIT
SCRIPTS=ROOT/'p1/scripts'
def replay(work,stop):
    src=work/'src/raphael'
    src.mkdir(parents=True)
    with tempfile.TemporaryFile(dir=work) as tar:
        subprocess.run(['git','-C',S,'archive',BASE,'userland/src','userland/mkeagl.py','xnu-env.sh'],stdout=tar,check=True)
        tar.seek(0)
        subprocess.run(['/usr/bin/tar','-xf','-','-C',src],stdin=tar,check=True)
    scratch=work/'series';scratch.mkdir()
    patches,touched=series['replay'](scratch,stop)
    check(len(patches)==stop,'patch replay incomplete')
    for n in sorted(touched):
        if n.startswith('userland/src/') or n=='xnu-env.sh':
            check((src/n).is_file() and (src/n).resolve()==src/n,'unexpected userland delta')
            shutil.copyfile(scratch/n,src/n)
    for dst,actual in ((src/'xnu-deps',S/'xnu-deps'),(src/'tools/mesa',S/'tools/mesa'),
                   (work/'src/openh264',P/'src/openh264'),(work/'out/analysis/20F66',P/'out/analysis/20F66')):
        dst.parent.mkdir(parents=True,exist_ok=True)
        dst.symlink_to(actual,target_is_directory=True)
    (work/'tmp').mkdir()
    (work/'out/probes').mkdir()
    (work/'tools/bin').mkdir(parents=True)
    (work/'tools/bin/llvm-ar').symlink_to(P/'tools/bin/llvm-ar')
    return src,hashlib.sha256(b''.join(bytes.fromhex(digest(p)) for p in patches)).hexdigest()
def run(stamp,stop):
    check(149<=stop<=999,'invalid patch level')
    folder,rec=candidate_input(stamp)
    root=verified('root-store')
    tree=U/'root-store'
    check(rec.get('handset_av') is True and rec['rear_warmup']==4 and matches_image(tree,root),'wrong candidate')
    expected=validate(tree)
    for name in ('lib/libhakios.gl.dylib','bin/radio-state','bin/wlan-check','bin/device-name'):
        check((tree/name).resolve()==tree/name,'unexpected component')
        expected[name]=digest(tree/name)
    builds=[('build-media.sh',[MEDIA]),('build-capture-defaults.sh',[DEFAULTS]),('build-sb.sh',[SB]),
            ('build-gl.sh',['lib/libhakios.gl.dylib']),('build-probes.sh',['bin/radio-state','bin/wlan-check','bin/device-name'])]
    with tempfile.TemporaryDirectory(prefix='av-userland-',dir=P/'out/rebuild') as tmp:
        work=Path(tmp).resolve()
        src,patch_hash=replay(work,stop)
        env={k:v for k,v in os.environ.items() if not k.startswith('P1_')}
        env.update(K20_WORK=str(work),P1_SB_PROFILE='warm',P1_SB_PREPARE='1',P1_PREVIEW_NEON='1',
            P1_VIDEO_NEON='1',P1_CAMERA_LIFETIME='1',P1_LINK_HEALTH='1',P1_CAMERA_AVC='1',
            P1_CAMERA_COMPATIBLE='1',P1_CAMERA_AUDIO_CLOCK='1',P1_STORE_AV='1')
        if rec.get('motion'):
            builds.append(('build-motion-user.sh',['lib/libhakios.dylib','lib/libp1.compass.dylib']))
            env['P1_MOTION_REVISION']='176' if rec.get('sense') else '161'
            if rec.get('sense'):builds.append(('build-store-light.sh',['bin/p1-light']))
        result={}
        def same(out,key):
            check(out.is_file() and out.resolve()==out and digest(out)==expected[key]==digest(tree/key),
                  'different rebuilt component '+key)
            result[key]=digest(out)
        for script,keys in builds:
            refresh=script=='build-gl.sh' and b'P1refresh:' in (tree/keys[0]).read_bytes()
            if refresh:
                import store_graphics
                store_graphics.verify(tree)
            subprocess.run(['bash',SCRIPTS/script,'refresh' if refresh else 'store'],env=env,cwd=work,check=True)
            for key in keys:
                base=work/'out/probes/store-av' if key==MEDIA else work/'out/probes'
                if script in ('build-motion-user.sh','build-store-light.sh'):
                    base=work/'out/probes'/('store-sense' if rec.get('sense') else 'store-motion')
                same(base/('p1.refresh.gl.dylib' if refresh else Path(key).name),key)
        output=src/'userland/obj';output.mkdir()
        subprocess.run(['bash','-ec','source ../xnu-env.sh; xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -O1 -bundle -framework CoreFoundation -o obj/HakiosAudio src/audio_plugin.c'],
            cwd=src/'userland',env=env,check=True)
        same(output/'HakiosAudio',AUDIO)
        libraries={}
        for k in ('libencoder.a','libcommon.a','libprocessing.a','LICENSE'):
            file=work/'out/avc/ios'/k
            check(file.resolve()==file and digest(file)==digest(P/'out/avc/ios'/k),'different OpenH264 input '+k)
            libraries[k]=digest(file)
        check(libraries['LICENSE']==expected[LICENSE] and digest(root)==rec['root_sha256'],'changed inputs')
        doc=dict(candidate=stamp,root_sha256=rec['root_sha256'],kernel_sha256=rec['kernel_sha256'],base=BASE,
            patches=stop,series_sha256=patch_hash,components=result,openh264_commit=COMMIT,openh264=libraries,
            rebuilt_static_libraries=True,byte_identical=True,accessed_device=False,
            reused=['Apple SDK and tools','20F66 dyld cache and symbols','Mesa library and GL registry'],
            scripts={n:digest(SCRIPTS/n) for n in ['env.sh','build-openh264.sh']+[k for k,_ in builds]})
        write_json(ROOT/f'evidence/p1/clean-store-av-{stamp}.json',doc)
        print('independent AV build:',len(result),'ARM64 files, three AVC archives and license match')
        return doc
if __name__=='__main__':
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('candidate')
    p.add_argument('--patches',type=int,required=True)
    a=p.parse_args()
    run(a.candidate,a.patches)
