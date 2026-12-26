"""Bind the RAM-only V24 probe to the board ABI and stock 20F66 shader library."""
from pathlib import Path
import json,os,shutil,stat,subprocess,sys,tempfile
from snapshot import ROOT,check
from pack_ram import P,S
from ios_images import digest,verified
from store_root import U,POOL,matches_image
from store_recovery import write_json
import metal_kernel as mk
OUT=P/'out/metal-v24'
TREE=U/'root-metal'
QC=OUT/'assets/default.metallib'
QC_PATH='System/Library/Frameworks/QuartzCore.framework/default.metallib'
QC_SHA='d7cdaaaf3e496bbed67ca83193075e2e0f040aee6567a278587cd81dbd5c4eb9'
TURNIP=OUT/'tu/src/freedreno/vulkan/libvulkan_freedreno.dylib'
TURNIP_SHA='df8dc463317b96b0decece817190d13b4dfccefad66ea391eff1edc7a4c2ceb5'
BRIDGE=OUT/'bridge-target/aarch64-apple-ios/release/libraphael_adreno_metal_bridge_ios16.a'
BRIDGE_SHA='0f66f37b1e6e44674981057d042a542671fe73729b71b2e8016529fd0a0e36d0'
JOBS=ROOT/'p1/src/rc-metal'
FILES={'bin/m2vtest':(OUT/'m2vtest',0o755),'lib/libvulkan_freedreno.dylib':(TURNIP,0o755),
       'share/QuartzCore.metallib':(QC,0o644),'etc/rc.jobs':(JOBS,0o644)}
CROSS={'lib/p1.g7.gl.dylib':'lib/libhakios.gl.dylib','lib/p1.refresh.gl.dylib':'lib/p1.refresh.gl.dylib'}
CROSS_SOURCES=('p1/src/metal/cross.inc','p1/src/metal/probe.c','p1/src/metal/surfaces.mm',
               'p1/src/metal/blur.inc','p1/src/metal/recipes.m','p1/src/rc-metal-cross','p1/src/gl-reuse.c',
               'p1/src/gl-span.h','p1/scripts/metal-frontend.sh','p1/scripts/gl_slots.py','p1/overlays/eagl-refresh.patch')

def cross_files(binary):
    if b'P1cross: published=' not in binary.read_bytes():return FILES
    import gl_refresh
    source=json.loads((ROOT/'evidence/p1/gl-refresh-inputs-221.json').read_bytes())
    saved=json.loads((ROOT/f'evidence/p1/store-root-{gl_refresh.BASE}.json').read_bytes())
    original=POOL/saved['root_sha256']
    files={**FILES,'etc/rc.jobs':(ROOT/'p1/src/rc-metal-cross',0o644),
           'lib/p1.g7.gl.dylib':(original/gl_refresh.BRIDGE,0o755),
           'lib/p1.refresh.gl.dylib':(P/'out/probes/p1.refresh.gl.dylib',0o755)}
    check(saved['byte_identical'] and saved['package']==source['desktop_package']==gl_refresh.BASE and
          all(digest(files[k][0])==source['files'][v] for k,v in CROSS.items()) and
          digest(U/'root'/gl_refresh.MESA)==source['files'][gl_refresh.MESA] and
          (ROOT/'p1/src/rc-metal-cross').read_text().splitlines()==JOBS.read_text().splitlines()+
          ['/redwood/bin/m2vtest interop g7','/redwood/bin/m2vtest interop refresh',
           '/redwood/bin/hello_dyn P1-Cross-return'],'different interop inputs')
    return files

def kernel():
    doc=json.loads((ROOT/'evidence/p1/metal-kernel-173.json').read_bytes())
    path=mk.DEST/'build/artifacts/kernel.macho'
    check(path.resolve()==path and doc['base']==mk.clean_kernel.BASE and doc['patches']==173 and
          set(doc['overlay'])==set(mk.ABI) and not doc['desktop_replaced'] and
          digest(path)==doc['kernel_sha256'] and path.stat().st_size==doc['bytes'] and
          digest(mk.DEST/'kernel'/mk.FB)==doc['framebuffer']==digest(S/'kernel'/mk.FB) and
          all(digest(mk.DEST/'kernel'/f)==doc['overlay'][f]==digest(S/mk.V/'kernel-overlay'/f)
              for f in mk.ABI),'unexpected NativeAdreno kernel')
    return path

def inputs():
    for name in ('userland/m2vtest.c','userland/bridge/NativeMetalBridge.h','userland/bridge/NativeMetalObjects.h',
                 'userland/NativeBridgeMetalFrontend.mm','userland/NativeBridgeMetalFrontend.h',
                 'userland/NativeRenderServer.h','userland/NativeGpuTrace.h','userland/SharedShaderCache.h',
                 'userland/QueuePriority.h','userland/NativeGpuLatency.h','userland/probe-v24.mm',
                 'userland/bridge/quartzcore_cache.mm','userland/bridge/quartzcore_blur_host.mm'):
        check((S/mk.V/name).read_bytes()==mk.gitdata(mk.V+'/'+name),'different probe source')
    check(TURNIP.resolve()==TURNIP and BRIDGE.resolve()==BRIDGE and digest(TURNIP)==TURNIP_SHA and
          digest(BRIDGE)==BRIDGE_SHA,'unexpected V24 dependencies')
    if not QC.exists():
        from spotlight_inputs import DMG,SOURCE
        check(SOURCE.resolve()==SOURCE and digest(SOURCE)==DMG,'wrong system dmg')
        QC.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=QC.parent) as td:
            subprocess.run(['7z','e','-y',str(SOURCE),QC_PATH],cwd=td,check=True,stdout=subprocess.DEVNULL)
            path=Path(td)/QC.name
            check(digest(path)==QC_SHA,'different QuartzCore library')
            path.rename(QC)
    check(QC.resolve()==QC and digest(QC)==QC_SHA and QC.read_bytes().startswith(b'MTLB'),'20F66 shader library')
    kernel()

def stage():
    inputs()
    check(TREE.resolve()==TREE and TREE.is_dir(),'not the disposable Metal tree')
    for name,(src,mode) in cross_files(OUT/'m2vtest').items():
        dst=TREE/name
        check(dst.resolve()==dst and (name=='etc/rc.jobs' or not dst.exists()),'unexpected existing probe file')
        shutil.copyfile(src,dst);dst.chmod(mode)

def validate():
    check(TREE.resolve()==TREE and (TREE/'etc/rc').read_bytes()==(ROOT/'p1/src/rc-p1').read_bytes(),
          'modified launch path')
    files=cross_files(TREE/'bin/m2vtest')
    for name,(src,mode) in files.items():
        p=TREE/name
        check(p.resolve()==p and digest(p)==digest(src) and stat.S_IMODE(p.stat().st_mode)==mode,'unstaged Metal file '+name)
    check(digest(QC)==QC_SHA and digest(TURNIP)==TURNIP_SHA and all(
          x in (TREE/'bin/m2vtest').read_bytes() for x in (b'QuartzCore metallib: %zu bytes',
          b'P1metal: dedicated=1 type=0',b'NativeAdrenoGpuPublished',b'TU_DARWIN_SERVICE')),'wrong graphic inputs')
    # All other files including SpringBoard and the GLES bridge must be the base image.
    base=U/'root'
    def inventory(tree):
        return {p.relative_to(tree).as_posix():(os.readlink(p) if p.is_symlink() else digest(p))
                for p in tree.rglob('*') if (p.is_file() or p.is_symlink()) and p.relative_to(tree).as_posix() not in files}
    check(inventory(TREE)==inventory(base),'non-probe changes to RAM root')
    return {name:digest(TREE/name) for name in files}

def preflight():
    k=kernel();image=verified('root-metal');inputs=validate()
    check(matches_image(TREE,image) and k.stat().st_size+image.stat().st_size+65536<=0x3f00000,
          'Metal volume mismatched or does not fit loader')
    facts=dict(kernel_sha256=digest(k),root_sha256=digest(image),root_bytes=image.stat().st_size,
               files=inputs,bridge_sha256=BRIDGE_SHA,desktop_modified=False,system_modified=False,
               library_origin=QC_PATH,build='20F66',device_tested=False,
               cross_expected='lib/p1.g7.gl.dylib' in inputs,
               cross_sources={k:digest(ROOT/k) for k in CROSS_SOURCES} if 'lib/p1.g7.gl.dylib' in inputs else {},
               device_notes_expected=b'P1surf: device_layout=' in (TREE/'bin/m2vtest').read_bytes(),
               bidirectional_expected=b'P1surf: directions=2' in (TREE/'bin/m2vtest').read_bytes(),
               triangle_expected=b'P1mesh: half=' in (TREE/'bin/m2vtest').read_bytes(),
               surfaces_expected=b'P1surf: begin=' in (TREE/'bin/m2vtest').read_bytes(),
               taps_expected=b'P1tap: half=' in (TREE/'bin/m2vtest').read_bytes(),
               blur_expected=b'P1blur: attempted=' in (TREE/'bin/m2vtest').read_bytes())
    write_json(ROOT/'evidence/p1/metal-probe-inputs.json',facts)
    return facts
if __name__=='__main__':
    os.umask(0o077)
    print({'inputs':inputs,'stage':stage,'preflight':preflight}[sys.argv[1]]())
