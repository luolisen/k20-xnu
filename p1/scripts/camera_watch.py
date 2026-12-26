"""Passive rear-camera diagnostics. Validate the actual image before boot."""
from pathlib import Path
import argparse,os
from snapshot import check,ROOT
from store_root import U,matches_image

JOBS=b'/redwood/bin/hello_dyn K20-P1-camera-watch\n/redwood/bin/radio-state &\n'
FORBIDDEN=('cam-clock','cam-gesture','ui-drag','battery_test','rwtouch','camera-count','av-controls',
           'guard-open','gl-surfaces','av-playback')

def verify(tree):
    check(tree.resolve()==tree and tree.is_dir(),'unexpected watch root')
    def contents(path):
        f=tree/path
        check(f.resolve()==f and f.is_file(),'missing or indirect watch member '+path)
        return f.read_bytes()
    check(contents('etc/rc.jobs')==JOBS==(ROOT/'p1/src/rc-camwatch').read_bytes(),
          'unexpected passive boot actions')
    rc=(ROOT/'p1/src/rc-p1').read_bytes()
    tail=b'exec /sbin/launchd.ios\n'
    check(rc.endswith(tail) and contents('etc/rc')==rc[:-len(tail)]+b'/redwood/bin/wlan-check gate\n'+tail,
          'unexpected early actions')
    check(all(not os.path.lexists(tree/'bin'/name) for name in FORBIDDEN),'active test in passive boot')
    check(contents('etc/inject.conf')==(U/'root/etc/inject.conf').read_bytes()+
          b'/redwood/lib/libp1.camera-health.dylib Camera\n','wrong passive injection list')
    check(contents('fw/raphael-camera-rear-only')==b'rear-only\n' and
          not os.path.lexists(tree/'fw/raphael-camera-front-ready'),'rear only')
    media=contents('lib/libhakios.media.dylib')
    check(all(key in media for key in (b'P1src: n=',b'P1sink: frame',b'P1cpu: worker',
          b'Raphael prefetch drained:',b'Raphael stream start accepted:')) and
          b'kg.edu.alan.k20.preview.active' not in media and b'P1 crop probe:' not in media,
          'unexpected watch media bridge')
    check(b'p1camwait: pid=' in contents('lib/libp1.camera-health.dylib') and
          b'kg.edu.alan.k20.camera.query' not in contents('lib/libhakios.sb.dylib'),
          'missing passive observer or gesture bridge present')

def check_image(image):
    tree=U/'root-camwatch'
    verify(tree)
    check(image.name=='root-camwatch.apfs' and matches_image(tree,image),'passive volume differs from files')

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=['verify','image'])
    ap.add_argument('path',type=Path)
    a=ap.parse_args()
    (verify if a.action=='verify' else check_image)(a.path.absolute())
    print('passive camera diagnostics verified',a.action)
