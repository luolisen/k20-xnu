"""Exercise both preview implementations on synthetic full-size frames, locally."""
import argparse,os,platform,re,statistics,subprocess,tempfile
from pathlib import Path
from snapshot import ROOT,check
from ios_images import digest
from store_recovery import write_json
import camera_tuning as tuning

def run(video=False):
    check(platform.machine()=='arm64','native ARM64 NEON required')
    source=tuning.S/'userland/src'
    test=ROOT/'p1/tests/camera_vector.c'
    inputs=[source/n for n in ('camera_isp.c','camera_isp.h','hakios.camera.h')]+[test]
    hashes={p.name:digest(p) for p in inputs}
    blob,info=tuning.build()
    flags=['-std=c11','-O2','-Wall','-Wextra','-Werror','-DP1_PREVIEW_NEON=1']
    width,height,stride=(1920,1080,1984) if video else (1504,1128,1536)
    if video:flags.append('-DP1_VIDEO_NEON=1')
    compiler=subprocess.check_output(['clang','--version'],text=True).splitlines()[0]
    results=[]
    with tempfile.TemporaryDirectory(prefix='p1-isp-') as tmp:
        d=Path(tmp);table=d/'tuning';table.write_bytes(blob)
        for sanitized in (True,False):
            exe=d/('check' if sanitized else 'bench')
            extra=['-fsanitize=address,undefined','-fno-sanitize-recover=all'] if sanitized else []
            subprocess.run(['clang',*flags,*extra,'-I',source,test,'-o',exe],check=True)
            for _ in range(1 if sanitized else 3):
                line=subprocess.check_output([exe,table,'1'],text=True).strip()
                match=re.fullmatch(rf'exact=128 accelerated=112 full=128 row_pairs={128*height//2} scalar_ms=(\d+\.\d+) candidate_ms=(\d+\.\d+)',line)
                check(match and min(map(float,match.groups()))>0,'incomplete full-frame check')
                print('sanitized' if sanitized else 'timed',line,flush=True)
                if not sanitized:
                    a,b=map(float,match.groups())
                    results.append(dict(scalar_ms=a,candidate_ms=b,ratio=round(a/b,4)))
    check(all(digest(p)==hashes[p.name] for p in inputs),'source changed during benchmark')
    doc=dict(compiler=compiler,arch=platform.machine(),cpu=subprocess.check_output(
        ['/usr/sbin/sysctl','-n','machdep.cpu.brand_string'],text=True).strip(),
        flags=flags,sources=hashes,tuning_sha256=info['output_sha256'],raw_size=[4000,3000],
        raw_stride=5008,output_size=[width,height],output_stride=stride,full_frames_per_run=128,
        accelerated=112,identity_size_fallback=16,extra_fallback_checks=7,output_byte_identical=True,
        asan_ubsan_full_pass=True,synthetic_input=True,device_measurement=False,
        render_only=True,timing_runs=results,median_ratio=statistics.median(r['ratio'] for r in results))
    target='camera-video-host.json' if video else 'camera-vector-host.json'
    write_json(ROOT/'evidence/p1'/target,doc)
    return doc

if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--video',action='store_true',help='test the optional 1080p path')
    print('median factor',run(parser.parse_args().video)['median_ratio'])
