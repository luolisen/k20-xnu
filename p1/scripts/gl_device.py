"""Audit one boot that ran both bridge libraries on the same GPU, before launchd."""
import argparse,hashlib,json,os,re,subprocess,sys,tempfile
from pathlib import Path
from snapshot import ROOT,PRIVATE,check
from pack_ram import P,S,unpack_xnup
from ios_images import digest
from store_recovery import write_json
from camera_cycles import sequences
from store_root import U,POOL

ROW=re.compile(r'^P1tile: build=(original|candidate) pass=(\d+) renderer=FD640 accepted=(\d+) first_reject=(\d+) rejected=(\d+)/(\d+)/(\d+) verified=(\d+) bad=(\d+) mismatch=(\d+)/(\d+)/(\d+) gl=(\d+)$',re.M)
STAT=re.compile(r'^P1gl: frame=(\d+) live=(\d+) peak=(\d+) capacity=(\d+) created=(\d+) rebound=(\d+) deleted=(\d+) failed=(\d+)$',re.M)
def audit(text):
    check(text.count('$ exec /sbin/launchd.ios')==1,'expected one launchd handover')
    before=text.split('$ exec /sbin/launchd.ios')[0]
    marks=['$ /redwood/bin/gl-surfaces '+k for k in ['original','candidate']]
    check(all(before.count(m)==1 for m in marks) and before.index(marks[0])<before.index(marks[1]),'test order')
    stages=before.split(marks[0])[1].split(marks[1])
    data={}
    for name,t in zip(['original','candidate'],stages):
        check(t.count('P1tile: begin build='+name+' requested=432')==1 and
              t.count('P1tile: end build='+name)==1 and not any(x in t for x in
              ['P1tile: abort','A SHADER DOES NOT COMPILE','GPU is not done','panic(cpu']),'incomplete '+name)
        start=t.index('P1tile: begin build='+name)
        end=t.index('P1tile: end build='+name)
        matches=list(ROW.finditer(t))
        rows=[m.groups() for m in matches]
        check(t.count('P1tile: build=')==3 and
              [r[:2] for r in rows]==[(name,str(i)) for i in range(3)] and
              all(start<m.start()<end for m in matches),'pass order or renderer')
        if name=='candidate':
            check('P1tile: mismatch' not in t and 'P1gl: allocation failed' not in t,
                  'candidate reported a pixel or allocation failure')
        samples=[]
        for r in rows:
            p,accepted,first,y,u,a,good,bad,my,mu,ma,gl=map(int,r[1:])
            check(accepted+y+u+a==432 and good+bad==144 and gl==0,'incomplete sample')
            if name=='candidate':
                check((accepted,first,good,bad,my,mu,ma)==(432,0,144,0,0,0,0),'candidate did not preserve all samples')
            else:
                check((accepted,first,good,bad)==(256,257,85,59) and (y,u,a)==(58,59,59) and
                      (my,mu)==(58,59) and ma in (58,59),
                      'baseline failure not reproduced')
            samples.append(dict(index=p,accepted=accepted,first_rejection=first or None,rejected_y_uv_mask=[y,u,a],
                               correct=good,incorrect=bad,mismatch_y_uv_mask=[my,mu,ma],gl_error=gl))
        data[name]=samples
    st=STAT.findall(stages[1])
    check(len(st)==1 and t.count('P1gl: frame=')==1 and
          matches[-1].end()<t.index('P1gl: frame=')<end,'missing or misplaced final accounting')
    frame,live,peak,cap,created,rebound,deleted,failed=map(int,st[0])
    check(frame==3 and live==rebound==failed==0 and peak==432 and cap>=peak and created==deleted==1296,'unbalanced image table')
    data['candidate_totals']=dict(peak=peak,capacity=cap,created=created,deleted=deleted,remaining_bindings=live,
        failed=failed,verified_groups=sum(r['correct'] for r in data['candidate']))
    return data

def replay(tree,image):
    if not (tree.is_dir() and tree.resolve()==tree and (tree/'bin/gl-surfaces').is_file() and
            not (tree/'fw/raphael-hall.bin').exists() and not (tree/'fw/network').exists()):return False
    with tempfile.TemporaryDirectory(dir=P/'out/rebuild') as wd:
        out=Path(wd)/'root-device.apfs'
        subprocess.run([sys.executable,S/'tools/apfs/mkapfs.py','-z','--plain','fw','--time','1683900000',
            '-o',out,'redwood='+str(tree)],check=True,stdout=subprocess.DEVNULL)
        return digest(out)==digest(image)

def preserve(image):
    check(POOL.is_dir() and POOL.resolve()==POOL and not POOL.stat().st_mode&0o077,'unsafe private input pool')
    dst=POOL/digest(image)
    if not dst.exists():
        check(not dst.is_symlink(),'unsafe image path')
        for src in [U/'root-device',*sorted(U.glob('.prior-diag.*/root'))]:
            if not replay(src,image):continue
            with tempfile.TemporaryDirectory(dir=POOL,prefix='.graphics-') as tmp:
                copy=Path(tmp)/'tree';subprocess.run(['/bin/cp','-a',src,copy],check=True)
                check(replay(copy,image),'private tree mismatch')
                copy.rename(dst)
            break
    check(replay(dst,image),'missing matching GL image')
    return dst

def report(n):
    d=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    check(d['manual_return_verified'] and d['returned_store']['installed_slot_verified'] and
          d['springboard_finished'] and d['installed_source']['data']=='ram' and not d['kernel_panic_in_received_log'],
          'incomplete trial')
    run=PRIVATE/'runs'/d['run'];trial=P/f'out/validated/ios-{n}'
    image=trial/'root-device.apfs'
    parts=unpack_xnup((run/'ios.xnup').read_bytes())
    check(digest(image)==d['root_sha256'] and image.read_bytes()==parts['ramdisk'] and
          digest(trial/'kernel.macho')==d['kernel_sha256'] and parts['kernel']==(trial/'kernel.macho').read_bytes(),'trial mismatch')
    tree=preserve(image)
    hashes={name:digest(tree/name) for name in ('bin/gl-surfaces','lib/p1.original.gl.dylib','lib/libhakios.gl.dylib','lib/libOSMesa.8.dylib')}
    check(hashes['lib/p1.original.gl.dylib']=='79a5c1867e57d6c2b47f7e823ffeb8494cad5189718ed3e5974f057da79e4807',
          'reference library changed')
    # Use a single complete early snapshot. Do not count repeated USB ring reads.
    snaps=sorted(run.glob('live-*.log'),key=lambda p:int(p.stem[5:]))
    f=next(f for f in snaps if b'$ exec /sbin/launchd.ios' in f.read_bytes() and b'P1tile: begin build=original' in f.read_bytes())
    t=f.read_bytes().decode('utf8','replace').replace('\r','')
    result=dict(trial=n,run=d['run'],root_sha256=d['root_sha256'],kernel_sha256=d['kernel_sha256'],
                early_capture=f.name,components=hashes,renderer='FD640',physical_device=True,offscreen=True,
                user_app_test=False,**audit(t))
    write_json(ROOT/f'evidence/p1/gl-device-{n}.json',result);print(result['candidate_totals'])
if __name__=='__main__':
    os.umask(0o077)
    a=argparse.ArgumentParser();a.add_argument('trial',type=int);report(a.parse_args().trial)
