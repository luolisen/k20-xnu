"""Observe GNSS and sensor service in RAM, with no automated UI or AV stimulus."""
import os,stat
from snapshot import ROOT,check
from pack_ram import P,S
from ios_images import digest
JOBS=ROOT/'p1/src/rc-loc-passive'
READER=JOBS.with_name('rc-loc-reader')
PROGRAM=P/'out/probes/motion/p1-gnss'

def jobs(reader=False):
    data=JOBS.read_bytes()
    check(data==b'/redwood/bin/hello_dyn K20-P1-GNSS-passive\n/redwood/bin/radio-state &\n/redwood/bin/p1-light &\n',
          'unexpected quiet workload')
    if reader:
        data+=b'/redwood/bin/p1-gnss &\n'
        check(data==READER.read_bytes(),'unexpected receiver workload')
    return data

def install(tree):
    from store_root import U
    check(tree==U/'root-device' and tree.resolve()==tree and (tree/'bin').resolve()==tree/'bin' and
          PROGRAM.resolve()==PROGRAM,'GNSS reader in temporary root only')
    dst=tree/'bin/p1-gnss'
    with dst.open('xb') as out:out.write(PROGRAM.read_bytes())
    dst.chmod(0o755)

def selected(tree):
    content=(tree/'etc/rc.jobs').read_bytes()
    app=tree/'bin/p1-gnss'
    if os.path.lexists(app):
        check(content==jobs(True) and app.resolve()==app and stat.S_IMODE(app.stat().st_mode)==0o755
              and digest(PROGRAM)==digest(app) and b'Raphael private RAM GNSS receiver' in
              (S/'build/artifacts/kernel.macho').read_bytes(),'unpaired GNSS client')
        raw=app.read_bytes()
        check(all(k in raw for k in (b'kern.p1_gnss',b'P1reader: sample=',b'CLLocationCoordinate2DIsValid',
                b'locationServicesEnabled',b'initWithCoordinate:')) and not any(v in raw for v in
                (b'CLSimulationManager',b'requestAlwaysAuthorization',b'requestWhenInUseAuthorization',
                 b'startUpdatingLocation',b'https://')),'unexpected GNSS executable')
        return True
    check(content!=jobs(True),'missing GNSS reader')
    return content==jobs()

def light_jobs(tree):
    return jobs((tree/'bin/p1-gnss').is_file()) if selected(tree) else (ROOT/'p1/src/rc-light').read_bytes()

def observed(t):
    check(t.count('$ /redwood/bin/hello_dyn K20-P1-GNSS-passive')==1 and
          'P1light: begin=1' in t and 'P1loc: selected=2 low_power_only=1 nv_ram=1' in t and
          not any(s in t for s in ('K20/P1 playback ','P1core:','P1act:','P1buzz:','P1erm:','P1feel:',
               'P1torch:','P1launch:','P1cm:','P1light: write=','$ /redwood/bin/rwtouch',
               '$ /redwood/bin/av-playback','raphael-haptic: PLAY accepted','P1light: exception=')),
          'missing passive client or unexpected stimulus')
    return dict(workload='GNSS, sensor DSP, read-only brightness and radio status',
        scripted_ui=False,fixture_playback=False,haptic_stimulus=False,brightness_writes=False,
        user_reference_used=False)
