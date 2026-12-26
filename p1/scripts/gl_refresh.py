"""Audit repeated images in the actual G7 GLES bridge and a scoped RAM build."""
import hashlib,json,os,re,statistics,sys
from snapshot import ROOT,PRIVATE,check
from pack_ram import P,S,unpack_xnup
from ios_images import digest,verified
from store_root import U,POOL,matches_image
from store_recovery import write_json
from field_link import reads
from camera_cycles import sequences

BASE='20261220T220151Z'
BRIDGE='lib/libhakios.gl.dylib'
MESA='lib/libOSMesa.8.dylib'
PROBES=('bin/gl-reuse','lib/p1.refresh.gl.dylib')
FILES=(BRIDGE,MESA,*PROBES,'etc/rc')
ORDER=['/redwood/bin/gl-reuse g7','/redwood/bin/gl-reuse refresh']
SOURCE=('p1/src/gl-reuse.c','p1/src/gl-span.h','p1/overlays/eagl-refresh.patch',
        'p1/scripts/build-gl.sh','p1/scripts/gl_slots.py','p1/scripts/build-gl-check.sh')

def verify(tree):
    saved=json.loads((ROOT/f'evidence/p1/store-root-{BASE}.json').read_bytes())
    original=POOL/saved['root_sha256']
    check(saved['byte_identical'] and saved['package']==BASE and
          all(digest(original/k)==digest(tree/k) for k in (BRIDGE,MESA)) and
          digest(tree/BRIDGE)=='13a136c7e799beb50b04f33cf1ab44ab8eb0c7c93e23dd5aa225fe96a66d047f',
          'G7 reference libraries changed')
    check(all(digest(tree/k)==digest(P/'out/probes'/k.split('/')[1]) for k in PROBES) and
          b'P1refresh:' in (tree/PROBES[1]).read_bytes() and b'P1refresh:' not in (tree/BRIDGE).read_bytes()
          and not (tree/'fw/network').exists() and not (tree/'fw/raphael-hall.bin').exists(),
          'wrong refresh client or board profile')
    base=(U/'root/etc/rc').read_text().splitlines()
    lines=(tree/'etc/rc').read_text().splitlines()
    check(lines[-4:]==['/redwood/bin/wlan-check gate',*ORDER,'exec /sbin/launchd.ios']
          and lines.count(ORDER[0])==lines.count(ORDER[1])==1 and base[-1]==lines[-1] and
          'p1.refresh.gl.dylib' not in (tree/'etc/rc.jobs').read_text(),'unexpected GL handoff')
    return {name:digest(tree/name) for name in FILES}

def preflight(n):
    tree=U/'root-device';img=verified('root-device')
    files=verify(tree)
    check(matches_image(tree,img),'GL boot tree differs from APFS')
    record=dict(trial=n,desktop_package=BASE,files=files,root_sha256=digest(img),
                sources={k:digest(ROOT/k) for k in SOURCE},kernel_sha256=digest(S/'build/artifacts/kernel.macho'),
                desktop_bridge_replaced=False)
    dest=ROOT/f'evidence/p1/gl-refresh-inputs-{n}.json'
    check(not dest.exists(),'duplicate GL trial')
    write_json(dest,record);return record

def parse(text):
    return comparison(text,ORDER,'$ exec /sbin/launchd.ios',gpu=False)

def comparison(text,order,end,*,gpu):
    """Parse two actual process lifetimes using their exact launch boundaries."""
    check(text.count(end)==1 and text.count('P1reuse:')==60 and not any(m in text for m in
          ('P1reuse: abort','P1refresh:','GPU is not done','panic(cpu','A SHADER DOES NOT COMPILE')),
          'incomplete refresh comparison')
    phase=text.split(end)[0]
    marks=['$ '+s for s in order]
    check(all(phase.count(k)==1 for k in marks) and phase.index(marks[0])<phase.index(marks[1]),
          'missing or duplicated refresh client')
    runs={}
    for version,part in zip(('g7','refresh'),phase.split(marks[0])[1].split(marks[1]),strict=True):
        rows=[s for s in part.splitlines() if 'P1reuse:' in s]
        check(rows.pop(0)==f'P1reuse: begin build={version} groups=2 rounds=13' and
              rows.pop()==f'P1reuse: end build={version}' and
              not re.search(r'^\[(?:exit status|killed by signal|could not run:)',part,re.M),'client did not exit normally')
        def take(names):
            m=rows and re.fullmatch('P1reuse: '+' '.join(k+r'=(\d+)' for k in names.split()),rows.pop(0))
            check(m,'unexpected GL reuse record')
            return dict(zip(names.split(),map(int,m.groups()),strict=True))
        groups=[]
        for group,(w,h) in enumerate(((128,64),(1280,720))):
            layout=take('group w h sy suv sm')
            check((layout['group'],layout['w'],layout['h'])==(group,w,h) and
                  layout['sy']>=w and layout['suv']>=w and layout['sm']>=33 and not layout['sm']%8,
                  'invalid plane stride')
            frames=[]
            for step in range(13):
                row=take('group frame locked rebind seed y u v a gl us')
                lock=step==0 or step%6 in (1,2)
                check((row['group'],row['frame'],row['locked'],row['rebind'])==(group,step,int(lock),step%2)
                      and row['seed'] in ((0,1,2,3) if lock or gpu else (0,)) and not row['gl'] and row['us']>0,
                      'invalid producer or consumer state')
                channels=[row[k] for k in 'yuva']
                check(all(v<=255 for v in channels),'invalid GL sample')
                def data(j):return [(31+group*11+j*19+k*47)&255 for k in range(4)]
                failed=[k for k,x,y in zip('yuva',channels,data(step),strict=True) if x!=y]
                prior=next((j for j in range(step) if data(j)==channels),None)
                check(step or not failed,'initial GL reading invalid')
                frames.append(dict(**row,wrong_channels=failed,whole_frame_from=prior))
            groups.append(dict(layout=layout,frames=frames))
        check(not rows,'extra GL frame')
        all_frames=[row for g in groups for row in g['frames']]
        normal=[r for r in all_frames if r['frame'] and r['seed']==3]
        direct=[r for r in all_frames if not r['locked'] and not r['seed']]
        def stats(items):
            return dict(samples=len(items),wrong=sum(bool(r['wrong_channels']) for r in items),
                        old_frame=sum(r['whole_frame_from'] is not None for r in items),
                        missed={c:sum(c in r['wrong_channels'] for r in items) for c in 'yuva'},
                        median_submit_and_read_us=statistics.median(r['us'] for r in items) if items else None)
        runs[version]=dict(groups=groups,all=stats(all_frames),seeded=stats(normal),unsignalled=stats(direct),
                           rebound=stats([r for r in direct if r['rebind']]),
                           retained=stats([r for r in direct if not r['rebind']]))
    check([g['layout'] for g in runs['g7']['groups']]==[g['layout'] for g in runs['refresh']['groups']] and
          [r['seed'] for g in runs['g7']['groups'] for r in g['frames']]==
          [r['seed'] for g in runs['refresh']['groups'] for r in g['frames']],'unmatched GL producer geometry or seeds')
    return dict(**runs,stale_reproduced=bool(runs['g7']['unsignalled']['old_frame']),
                refresh_correct=not runs['refresh']['all']['wrong'])

def report(n):
    e=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    pre=json.loads((ROOT/f'evidence/p1/gl-refresh-inputs-{n}.json').read_bytes())
    check(e['manual_return_verified'] and not e['kernel_panic_in_received_log'] and e['returned_store']['desktop']
          and e['returned_store']['installed_slot_verified'] and e['installed_source']['data']=='ram'
          and e['installed_source']['package']==BASE==pre['desktop_package'] and pre['trial']==n,
          'unverified temporary run or return')
    run=PRIVATE/'runs'/e['run'];trial=P/f'out/validated/ios-{n}'
    boot=unpack_xnup((run/'ios.xnup').read_bytes())
    for key,file,sha in [('kernel','kernel.macho','kernel_sha256'),('ramdisk','root-device.apfs','root_sha256')]:
        check(boot[key]==(trial/file).read_bytes() and digest(trial/file)==e[sha]==pre[sha],'GL payload differs')
    check(set(boot)=={'kernel','ramdisk','p1map','cmdline'} and b'ufs_write=0' in boot['cmdline'].split(),
          'unexpected storage scope')
    chunks=list(sequences(reads(run,run)))
    parts=[b for b in chunks if b'$ /redwood/bin/gl-reuse' in b]
    check(len(parts)==1,'ambiguous early GL output')
    text=parts[0].decode('utf8','replace').replace('\r','')
    result=dict(**pre,run=run.name,returned_store=e['returned_store'],device_tested=True,
                capture_sha256=hashlib.sha256(parts[0]).hexdigest(),desktop=e['springboard_finished'],
                scope='Private mutable IOSurfaces. Seeded locks and fenced CPU mapping writes. Last texel via GLES. No user pixels, App, camera or display replacement.',
                **parse(text))
    write_json(ROOT/f'evidence/p1/gl-refresh-{n}.json',result)
    return {k:result[k]['all'] for k in ('g7','refresh')}
if __name__=='__main__':
    os.umask(0o077)
    print({'preflight':preflight,'report':report}[sys.argv[1]](int(sys.argv[2])))
