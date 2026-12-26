"""Retain original USB reads for a numbered RAM trial in its local private directory."""
import argparse,json,os,re
from snapshot import PRIVATE,check,ROOT
from pack_ram import P,unpack_xnup
from camera_cycles import sequences

def retain(n):
    check(1<=n<=999,'unexpected trial')
    m=re.match(r'\d\d:\d\d:\d\dZ run (\d{8}T\d{6}Z) ios DEBUG\n',(P/f'logs/phone-ios-{n}.log').read_text())
    check(m,'missing trial stamp')
    run=PRIVATE/'runs'/m[1]
    obs=PRIVATE/'observations'/str(n)
    check(run.resolve()==run and obs.resolve()==obs and (run/'from-store.json').is_file() and
          json.loads((run/'from-store.json').read_bytes())['data']=='ram','wrong source')
    x=unpack_xnup((run/'ios.xnup').read_bytes())
    trial=P/f'out/validated/ios-{n}'
    check(x['kernel']==(trial/'kernel.macho').read_bytes() and x['ramdisk']==(trial/'root-audio.apfs').read_bytes()
          and b'ufs_write=0' in x['cmdline'].rstrip(b'\0').split(),'not a read-only audio trial')
    evidence=ROOT/f'evidence/p1/ios-{n}.json'
    if evidence.is_file():check(json.loads(evidence.read_bytes())['run']==run.name,'trial changed')
    out=obs/'log';out.mkdir(mode=0o700,parents=True,exist_ok=True)
    check(out.resolve()==out and not out.stat().st_mode&0o077 and out.stat().st_uid==os.getuid(),'unsafe observation folder')
    for path in run.glob('live-*.log'):
        check(path.resolve()==path and path.is_file() and re.fullmatch(r'live-\d{4,}\.log',path.name),'invalid read')
        dst=out/path.name
        if not dst.exists():os.link(path,dst)
        check(dst.resolve()==dst and path.samefile(dst),'different observation')
    files=sorted(out.glob('live-*.log'),key=lambda p:int(p.stem[5:]))
    check(files,'no USB reads')
    last=run/'before-stop.log'
    if evidence.is_file() and (run/'returned-store.json').is_file() and last.is_file() and last.resolve()==last and (
            files[-1].stat().st_mtime_ns<last.stat().st_mtime_ns<(run/'kernel.log').stat().st_mtime_ns):
        end=out/last.name
        if not end.exists():os.link(last,end)
    from field_link import reads
    files=reads(out,run)
    parts=list(sequences(files))
    for i,raw in enumerate(parts):
        target=obs/f'continuous-{i}.log'
        check(target.resolve()==target,'invalid output')
        temp=obs/f'.partial-{os.getpid()}'
        with temp.open('xb') as f:f.write(raw)
        temp.replace(target)
    print(n,run.name,len(files),'reads, continuous section lengths',[len(b) for b in parts])
if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('number',type=int)
    retain(parser.parse_args().number)
