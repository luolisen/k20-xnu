"""Re-run the same SpringBoard gestures with the G7 kernel and one GL change."""
import hashlib,json,os,re,statistics,sys
from snapshot import ROOT,PRIVATE,check
from pack_ram import P,unpack_xnup
from ios_images import digest,verified
from store_root import U,matches_image
from store_recovery import write_json
from field_link import reads
from camera_cycles import sequences
import trial_kernel,gl_refresh,ui_compare

BASE=gl_refresh.BASE
E=ROOT/'evidence/p1'
LIB=gl_refresh.BRIDGE
def reference():
    x=json.loads((E/'gl-refresh-inputs-221.json').read_bytes())
    check(x['desktop_package']==BASE and x['trial']==221 and not x['desktop_bridge_replaced'],
          'different GLES comparison')
    return {k:x['files'][v] for k,v in [('g7',LIB),('refresh','lib/p1.refresh.gl.dylib')]}

def preflight(n,kind):
    img=verified('root-perf')
    g=reference()
    tree=U/'root-perf'
    check(kind in g and matches_image(tree,img) and digest(tree/LIB)==g[kind] and
          all(not (tree/t).exists() for t in ['bin/gl-reuse','bin/m2vtest','fw/raphael-hall.bin','fw/network'])
          and (tree/'etc/rc.jobs').read_bytes()==(ROOT/'p1/src/rc-perf').read_bytes() and
          (tree/'etc/rc').read_bytes()==(ROOT/'p1/src/rc-p1').read_bytes() and
          digest(tree/gl_refresh.MESA)==json.loads((E/'gl-refresh-inputs-221.json').read_bytes())['files'][gl_refresh.MESA],
          'unexpected desktop test inputs')
    # Include all ancillary files and links including mode bits, not build times.
    parts=[]
    for p in sorted(tree.rglob('*')):
        key=p.relative_to(tree).as_posix()
        if key==LIB:continue
        parts.append((key,p.lstat().st_mode,os.readlink(p) if p.is_symlink() else digest(p) if p.is_file() else None))
    outside=hashlib.sha256(json.dumps(parts,separators=(',',':')).encode()).hexdigest()
    data=dict(trial=n,package=BASE,variant=kind,bridge=g[kind],root_sha256=digest(img),
        kernel_sha256=digest(trial_kernel.selected('perf',BASE)),other_entries=len(parts),other_sha256=outside,
        jobs=digest(tree/'etc/rc.jobs'),gesture=digest(tree/'bin/ui-drag'),sb=digest(tree/'lib/libhakios.sb.dylib'))
    path=E/f'gl-desktop-inputs-{n}.json'
    check(not path.exists(),'trial already staged')
    write_json(path,data)
    return {k:data[k] for k in ('trial','variant','bridge','other_sha256')}

def read(n):
    doc,ui=ui_compare.read(n)
    source=json.loads((E/f'gl-desktop-inputs-{n}.json').read_bytes())
    trial=P/f'out/validated/ios-{n}'
    d=PRIVATE/'runs'/doc['run']
    payload=unpack_xnup((d/'ios.xnup').read_bytes())
    check(source['trial']==n and source['package']==doc['installed_source']['package']==BASE and
          source['bridge']==reference()[source['variant']] and
          source['root_sha256']==doc['root_sha256'] and source['kernel_sha256']==doc['kernel_sha256'] and
          set(payload)=={'cmdline','kernel','ramdisk','p1map'} and payload['kernel']==(trial/'kernel.macho').read_bytes()
          and payload['ramdisk']==(trial/'root-perf.apfs').read_bytes() and
          {b'ufs_write=0',b'ufs=0',b'gpu=1',b'touch_lat=1'}<=set(payload['cmdline'].rstrip(b'\0').split()) and
          (trial/'trial-args').read_text().splitlines()[-1]=='--installed-kernel','wrong desktop test carrier')
    chunks=list(sequences(reads(d,d)))
    check(len(chunks)==1,'gaps in desktop capture')
    text=chunks[0].decode('utf8','replace').replace('\r','')
    faults={'refresh':text.count('P1refresh:'),'shader':text.count('A SHADER DOES NOT COMPILE'),
            'gpu_stall':text.count('GPU is not done'),'segv':len(re.findall(r'\bSIGSEGV\b',text)),
            'attach':len(re.findall(r'hakios-gl: -texImageIOSurface: target .*not done',text))}
    summary=ui_compare.summary(n,(doc,ui))
    motions=ui['motion']
    for k in ('present_ms','median_ms','max_ms','swaps'):
        summary[k]=statistics.median(r[k] for r in motions)
    return dict(**source,run=doc['run'],capture_sha256=hashlib.sha256(chunks[0]).hexdigest(),
                gl=doc['gl'],faults=faults,all_actions=len(motions),summary=summary,
                returned=doc['returned_store']['run'],visual_correctness_measured=False)

def compare(ns):
    states=[read(n) for n in ns]
    check(len(ns)==len(set(ns)) and {d['variant'] for d in states}=={'g7','refresh'} and
          all(all(st[k]==states[0][k] for k in ('other_sha256','kernel_sha256','jobs','gesture','sb'))
              for st in states),'different non-GL inputs')
    ui_compare.compare(ns)
    data=dict(runs=states,observed_faults=sum(sum(d['faults'].values()) for d in states),
       scope='Whole-screen present intervals during thirteen SpringBoard gestures. No pixels or camera. Medians of gesture statistics are not a system frame rate.')
    write_json(E/('gl-desktop-'+'-'.join(map(str,ns))+'.json'),data)
    return [(d['trial'],d['variant'],d['gl'],d['faults'],{k:d['summary'][k] for k in
             ('present_ms','median_ms','max_ms','swaps')}) for d in states]

if __name__=='__main__':
    os.umask(0o077)
    if sys.argv[1]=='preflight':print(preflight(int(sys.argv[2]),sys.argv[3]))
    elif sys.argv[1]=='report':print(compare(list(map(int,sys.argv[2:]))))
    else:raise SystemExit(2)
