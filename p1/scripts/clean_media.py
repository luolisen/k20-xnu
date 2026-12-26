"""Recompile the two camera-related userland bridges from the pinned tree.

Only the existing host tools, SDK and P1 scripts/includes are reused. The
temporary build has no access to the live output directory via K20_WORK.
"""
import argparse,hashlib,json,os,runpy,shutil,subprocess,tempfile
from pathlib import Path
from snapshot import ROOT,check
from pack_ram import S,P
from ios_images import digest
from store_camera import MEDIA,SB
from store_recovery import write_json

scripts=ROOT/'p1/scripts'
series=runpy.run_path(str(scripts/'check-series.py'))
def rebuild(cycle,stop):
    check(1<=cycle<=999 and 1<=stop<=999,'invalid release inputs')
    doc=json.loads((ROOT/f'evidence/p1/store-camera-{cycle}.json').read_bytes())
    check(doc['trial']==cycle and doc['preview_cycles']==3 and not doc['diagnostic_hooks'],
          'require a matched release preview')
    base=series['BASE']
    with tempfile.TemporaryDirectory(prefix='bridges-',dir=P/'out/rebuild') as tmp:
        work=Path(tmp).resolve();src=work/'src/raphael';src.mkdir(parents=True)
        (work/'tmp').mkdir()
        with tempfile.TemporaryFile(dir=work) as tar:
            subprocess.run(['git','-C',S,'archive',base,'userland/src','userland/mkeagl.py','xnu-env.sh'],stdout=tar,check=True)
            tar.seek(0)
            subprocess.run(['/usr/bin/tar','-xf','-','-C',src],stdin=tar,check=True)
        changes=work/'replay';changes.mkdir()
        patches,touched=series['replay'](changes,stop)
        check(len(patches)==stop,'patch replay incomplete')
        for name in touched:
            if name.startswith('userland/src/') or name=='xnu-env.sh':
                check((src/name).resolve()==src/name and (src/name).is_file(),'unexpected source')
                shutil.copyfile(changes/name,src/name)
        (src/'xnu-deps').symlink_to(S/'xnu-deps',target_is_directory=True)
        prep=doc.get('sidebar_preparation',False)
        check(type(prep) is bool and (not prep or stop>=77),'unsupported sidebar release')
        env={k:v for k,v in os.environ.items() if not k.startswith('P1_')}
        env.update(K20_WORK=str(work),P1_SB_PROFILE='warm',P1_SB_PREPARE=str(int(prep)))
        components=[('build-media.sh',MEDIA),('build-sb.sh',SB)]
        release='lib/libhakios.gl.dylib' in doc['matched_components']
        if doc.get('video_neon',False):
            check(release and stop>=94 and doc['video_neon'] is True,'invalid 1080p release')
            env['P1_VIDEO_NEON']='1'
        if release:
            check(stop>=89 and 'bin/radio-state' in doc['matched_components'],'incomplete preview input')
            env.update(P1_PREVIEW_NEON='1',P1_CAMERA_LIFETIME='1',P1_LINK_HEALTH='1')
            (src/'tools').mkdir()
            (src/'tools/mesa').symlink_to(S/'tools/mesa',target_is_directory=True)
            components.extend([('build-gl.sh','lib/libhakios.gl.dylib'),('build-probes.sh','bin/radio-state')])
        result={}
        for script,key in components:
            out=work/'out/probes'/Path(key).name
            check(not out.exists(),'stale bridge')
            subprocess.run(['bash',scripts/script,'store'],env=env,cwd=work,check=True)
            check(out.resolve()==out and digest(out)==doc['matched_components'][key],'bridge differs '+key)
            result[key]=digest(out)
        record=dict(cycle=cycle,base=base,patches=stop,matched=result,device_access=False,
              root_sha256=doc['store_sha256'],byte_identical=True,
              series_sha256=hashlib.sha256(b''.join(bytes.fromhex(digest(p)) for p in patches)).hexdigest(),
              scripts={n:digest(scripts/n) for n in ['env.sh']+[v[0] for v in components]},
              sb_include_sha256=digest(ROOT/'p1/src/sb-warm.inc'))
        if release:
            record['probe_sources']={n:digest(ROOT/'p1/src'/n) for n in ['radio-state.c','link-health.h']}
        if prep:record['sb_prepare_sha256']=digest(ROOT/'p1/src/sb-prepare.inc')
        write_json(ROOT/f'evidence/p1/clean-media-{cycle}.json',record)
        print('fresh ARM64 libraries matched',len(result),'cycle',cycle,flush=True)
        return record

if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('cycle',type=int)
    ap.add_argument('--patches',type=int,required=True)
    a=ap.parse_args()
    rebuild(a.cycle,a.patches)
