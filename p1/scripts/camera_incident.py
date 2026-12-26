"""Reconstruct the installed camera interruption without publishing raw logs."""
import hashlib,json,re
from datetime import datetime, timezone
from camera_stop import StopGuard
from pack_ram import P
from snapshot import ROOT, PRIVATE, check
from store_recovery import write_json

def examine():
    run='20261220T001341Z'
    d=PRIVATE/'runs'/run
    l=(d/'kernel.log').read_bytes()
    t=l.decode('utf-8','replace').replace('\r','')
    host=(P/'logs'/('observe-from-70-'+run+'.log')).read_text()
    summary=json.loads((ROOT/f'evidence/p1/store-live-{run}.json').read_text())
    def match(pat,text=t):
        m=re.search(pat,text,re.M)
        check(m is not None,'missing incident event '+pat)
        return m
    launch=match(r'\|(\d{4}-\d\d-\d\d [0-9:.]+) [^\n]*com\.apple\.camera\[.*?Successfully spawned Camera\[(\d+)\]')
    segment=t[launch.end():]
    contacts=re.findall(r'^([0-9-]+ [0-9:.]+)\+0000 backboardd.*?\[TouchEvents\] contact \d+ presence: (touching|none)',segment,re.M)
    first=match(r'PrimaryScaler: the first picture given',segment)
    stopped=match(r'raphael-touch: poller stopped=1 before CPU shutdown',segment)
    fault=match(r"kernel's camera has had a fault: frame read returned -1 errno=(\d+).*?frames=(\d+) graph=1",segment)
    ex=match(r'\|([0-9-]+ [0-9:.]+) [^\n]*com\.apple\.camera\[.*?\['+launch[2]+r'\]\) <Notice>: exited due to exit\(0\)',segment)
    rate=match(r'Raphael output rate: output=PrimaryScaler callbacks=(\d+) elapsed=([0-9.]+) ms fps=([0-9.]+)',segment)
    requested=match(r'^([0-9:]+Z) requested manual kernel return$',host)[1]
    stop=match(r'^\[\s*([0-9.]+)\]: loader: persistent stop requests orderly XNU shutdown')
    parked=match(r'^\[\s*([0-9.]+)\]: raphael-af: end parked=1 power/pin-restore=1',t[stop.end():])
    end=match(r'^\[\s*([0-9.]+)\]: raphael-camera: session=2 end ok=1 stopped=1 cleanup=1 completed=(\d+) delivered=(\d+) elapsed=(\d+) ms',t[stop.end():])
    check(contacts and first.start()<stopped.start()<fault.start()<ex.start() and
          float(stop[1])<float(parked[1])<float(end[1]) and rate[1]==end[3]==fault[2] and
          summary['clean'] and summary['orderly'] and not summary['panic'] and not summary['timer_expired'],'inconsistent stop')
    guard=StopGuard()
    for f in sorted(d.glob('live-*.log')):guard.observe(f.read_bytes())
    check(guard.busy,'camera not detected in pre-stop snapshot')
    return dict(run=run,boot=summary['data'][1],kernel_log_sha256=hashlib.sha256(l).hexdigest(),
        launch_device_utc=launch[1],last_contact_device_utc=contacts[-1][0],contact_transitions=len(contacts),
        stop_queued_host_utc=datetime.fromtimestamp((d/'request-stop').stat().st_mtime,timezone.utc).isoformat(),
        stop_sent_host_utc=requested,app_exit_device_utc=ex[1],app_exit_status=0,
        kernel_uptime_seconds=dict(orderly_stop=float(stop[1]),af_parked=float(parked[1]),session_closed=float(end[1])),
        frames_completed=int(end[2]),frames_read=int(end[3]),callbacks=int(rate[1]),callback_fps=float(rate[3]),
        read_errno_after_touch_shutdown=int(fault[1]),active_at_host_request=True,guard_would_defer=True,
        orderly_shutdown=summary['orderly'],clean=summary['clean'],timer_expired=summary['timer_expired'],
        panic=summary['panic'],on_screen_responsiveness_measured=False)
if __name__=='__main__':
    doc=examine()
    write_json(ROOT/f"evidence/p1/camera-stop-{doc['run']}.json",doc)
    print(doc)
