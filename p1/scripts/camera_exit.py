"""Compare active-preview exits. Only disposable guarded RAM trials qualify."""
import argparse,json,re
from snapshot import ROOT,PRIVATE,check
from pack_ram import P,unpack_xnup
from ios_images import digest
from store_dev import check_profile
from store_recovery import write_json

MARK='--- the host asked for the end of the run: back to the loader ---'
ERROR="the kernel's camera has had a fault: frame read returned -1 errno=5 "
CANCEL='Raphael frame read cancelled during orderly shutdown, frames='
def inspect(n):
    doc=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    d=PRIVATE/'runs'/doc['run'];src=P/f'out/validated/ios-{n}'
    check(all((d/x).is_file() for x in ('guarded-cycle','interrupt-camera','from-store.json','request-stop')) and
          not any((d/x).exists() for x in ('installed-package','use-var','lab.map')) and doc['manual_return_verified']
          and doc['returned_store']['installed_slot_verified'] and not doc['kernel_panic_in_received_log'],'unsafe or incomplete run')
    blob=unpack_xnup((d/'ios.xnup').read_bytes());cmd=blob['cmdline'].rstrip(b'\0').decode('ascii')
    check_profile(d,cmd)
    check('p1_ui_guard=1' in cmd.split() and blob['ramdisk']==(src/'root-camcycle.apfs').read_bytes()
          and digest(src/'root-camcycle.apfs')==doc['root_sha256'] and blob['kernel']==(src/'kernel.macho').read_bytes()
          and digest(src/'kernel.macho')==doc['kernel_sha256'],'wrong trial components')
    t=(d/'kernel.log').read_bytes().decode('utf8','replace').replace('\r','').split('--- kernel message buffer ---')[0]
    check(t.count(MARK)==1 and 'emergency rear' not in t and 'session drain=0' not in t,'not a normal return')
    before,stop=t.split(MARK)
    early='Raphael stream worker ended before stop'
    check(ERROR not in before and CANCEL not in before and early not in before and 'graph=1 delivered=' in before,
          'no active streaming proof or previous fault')
    end=re.findall(r'raphael-camera: session=(\d+) end ok=1 stopped=1 cleanup=1 completed=(\d+) delivered=(\d+) elapsed=(\d+) ms',stop)
    check(len(end)==1 and 'rear switch drain=1' in stop and 'close/retract sequence=1' in stop and
          'rear ID probe MATCHED; restore verified' in stop,'missing hardware restoration')
    session,frames,read,ms=map(int,end[0])
    check(frames>=read>0 and ms>0,'invalid frame counts')
    hits=re.findall(r'Raphael callback gaps: output=PrimaryScaler callbacks=(\d+) max=([0-9.]+) ms ge100=(\d+) ge250=(\d+)',before)
    last=None
    if hits and int(hits[-1][0])<=read:
        count,gap,a,b=hits[-1]
        last=dict(callbacks=int(count),max_ms=float(gap),ge100=int(a),ge250=int(b))
    return dict(trial=n,run=d.name,root_sha256=doc['root_sha256'],kernel_sha256=doc['kernel_sha256'],
        ram_data=True,sensor_session=session,elapsed_ms=ms,completed=frames,delivered=read,cleanup_verified=True,
        last_periodic_gap_report=last,read_eio_after_stop=ERROR in stop,cancelled=CANCEL in stop,
        explicit_drain='orderly session drain=1' in stop,emergency_rear_reset=False,installed_return=True,
        worker_exited_before_graph_stop=early in stop,graph_join_after_host_request='worker-joined=1' in stop,
        preview_cycle_acceptance=doc['camera_cycles']['all_cycles_verified'])

def compare(a,b):
    x,y=inspect(a),inspect(b)
    check(x['root_sha256']==y['root_sha256'] and x['kernel_sha256']!=y['kernel_sha256'] and
          x['read_eio_after_stop'] and not x['cancelled'] and not x['explicit_drain'] and
          y['cancelled'] and y['explicit_drain'] and not y['read_eio_after_stop'],'expected cancellation contrast missing')
    write_json(ROOT/f'evidence/p1/camera-exit-{a}-{b}.json',dict(baseline=x,candidate=y,
        scope='host-requested stop during preview in RAM; tests sensor release and read cancellation only',
        limitation='The host asked for termination before a graph Stop. No claim of a completed application-side join.'))
    print('active RAM preview exit',a,'EIO,',b,'ECANCELED; both sensors restored')
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('baseline',type=int);p.add_argument('candidate',type=int)
    a=p.parse_args();compare(a.baseline,a.candidate)
