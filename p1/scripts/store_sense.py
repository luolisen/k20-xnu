"""On-demand handset feedback and ambient light on the passive AV profile.

Only the profile changes. There is no test player, automatic gesture, USB
motor command, torch operation or preference write in the added user client.
"""
import json,os,re,stat
from pathlib import Path
from snapshot import ROOT,check
from ios_images import digest
from pack_ram import P
from store_root import U,POOL
import light_inputs

OUTPUT=P/'out/probes/store-sense'
LIGHT=Path('bin/p1-light')
JOB=Path('etc/rc.jobs')
COMPASS=Path('lib/libp1.compass.dylib')
def jobs(enabled):
    original=(ROOT/'p1/src/rc-store').read_bytes()
    check(original.splitlines()==[b'/redwood/bin/hello_dyn K20-P1-store',b'/redwood/bin/radio-state &',
          b'/redwood/bin/device-name initialize-store &'] and original.endswith(b'\n'),'base job set changed')
    return original+(b'/redwood/bin/p1-light &\n' if enabled else b'')

def selected(tree):
    return os.path.lexists(tree/LIGHT)

def validate(tree,*,compiled=False):
    check(tree.resolve()==tree and (tree==U/'root-store' or (tree.parent==POOL and
          re.fullmatch('[0-9a-f]{64}',tree.name))),'unexpected service tree')
    f=tree/LIGHT
    check(f.resolve()==f and f.is_file() and f.stat().st_nlink==1 and stat.S_IMODE(f.stat().st_mode)==0o755 and
          (tree/JOB).read_bytes()==jobs(True) and light_inputs.curve()==(light_inputs.SOURCE/'p1-light-curve.h').read_bytes(),
          'unexpected store light client')
    if compiled:check(digest(f)==digest(OUTPUT/f.name),'different compiled ambient service')
    code=f.read_bytes()
    check(all(s in code for s in (b'kern.p1_light',b'p1_slpi=12',b'P1ambient: store=1',b'kern.hakios.brightness_panel',
        b'BKSDisplayBrightnessSetWithImplicitTransaction',b'var_hfs=ufs_darwin_data',b'p1_av=2')) and not any(
        s in code for s in (b'--ram-auto',b'torch_test',b'P1torch:',b'BKSHIDServicesGetBacklightFactor',
          b'BKSDisplayBrightnessSetAutoBrightnessEnabled',b'posix_spawn',b'p1_slpi=10')),'test behavior in passive client')
    check(all(not os.path.lexists(tree/n) for n in ('fw/p1-orbits.bin','bin/av-playback','bin/p1-motion','bin/av-mic',
          'bin/m2vtest','bin/guard-open','fw/network','fw/raphael-oem-lift')),'test entry in passive boot volume')
    return {str(LIGHT):digest(f)}

def verify_inputs(tree,raw):
    validate(tree,compiled=True)
    check(all(k in raw for k in (b'P1act: store=1 usb=0 imu=0 stimulus=0',b'P1act: ready=1 wf=0 min_gap_ms=150',
          b'Raphael ambient light and proximity state')),'unverified actuator or ALS kernel')
    import slpi_inputs,board_refs
    from board import cells
    dt=slpi_inputs.board.tree()
    k='/soc/qcom,spmi@c440000/qcom,pm8150b@3/qcom,haptics@c000'
    p=dt[k];w=dt[k+'/wf_0']
    check(p['compatible']==b'qcom,haptics\0' and p['qcom,actuator-type']==b'erm\0' and
          cells(p['reg'])==[0xc000,256] and cells(p['qcom,vmax-mv'])==[3000] and
          cells(p['qcom,play-rate-us'])==cells(w['qcom,wf-play-rate-us'])==[6667] and
          cells(w['qcom,effect-id'])==[0] and cells(w['qcom,wf-vmax-mv'])==[3000] and
          w['qcom,wf-pattern']==bytes([0x3e]*3) and w['qcom,wf-brake-pattern']==bytes([1,0,0,0]) and
          'qcom,lra-auto-resonance-disable' in w,'different board actuator')
    driver=board_refs.source('drivers/input/misc/qti-haptics.c').read_text()
    check(re.search(r'#define HAP_VMAX_MV_LSB\s+116\b',driver) and
          re.search(r'#define HAP_PLAY_RATE_US_LSB\s+5\b',driver),'different board waveform units')
    for n in (203,204):
        r=json.loads((ROOT/f'evidence/p1/gnss-device-{n}.json').read_bytes())
        check(r['peripherals']['pattern_matched'] and r['peripherals']['erm_worker_fault_free'] and
              r['light']['changed_and_confirmed'] and r['light']['matched']>=1 and
              digest(P/f'out/validated/ios-{n}/kernel.macho')==r['kernel_sha256'] and
              digest(P/f'out/validated/ios-{n}/root-device.apfs')==r['root_sha256'],'ambient or pulse reference missing')
    check(json.loads((ROOT/'evidence/p1/gnss-device-202.json').read_bytes())['peripherals']['physical_pulse_confirmed'],
          'missing original handheld replay')

def stage(tree):
    check(tree==U/'root-store' and tree.resolve()==tree and (tree/JOB).read_bytes()==jobs(False)
          and not selected(tree),'unexpected store light destination')
    with (tree/LIGHT).open('xb') as f:f.write((OUTPUT/LIGHT.name).read_bytes())
    (tree/LIGHT).chmod(0o755)
    check((tree/JOB).resolve()==tree/JOB and (tree/JOB).stat().st_nlink==1,'unsafe startup job file')
    (tree/JOB).write_bytes(jobs(True))
    validate(tree,compiled=True)

def runtime(text):
    from gnss_device import light,records
    check(not any(x in text for x in ('P1buzz:','P1core:','P1erm:','P1feel:','P1torch:','P1loc: selected=',
           'P1light: exception=','raphael-haptic: bounded','raphael-haptic: SPMI transfer failed',
           'raphael-haptic: write reg=','P1act: sample=')),'unexpected stimulus, failure or diagnostic')
    check(text.count('P1ambient: store=1 policy=1 sensor=1 preference_writes=0')==1 and
          text.count('raphael-haptic: type=0x15 subtype=0x9 writable=1')==1,'missing ambient client or PMIC identity')
    act=records(text,'P1act')
    check(act[:2]==[dict(ready=1,wf=0,min_gap_ms=150),dict(store=1,usb=0,imu=0,stimulus=0)],
          'actuator not using the on-demand path')
    end=re.findall(r'(?m)^raphael-haptic: quiesced events=(\d+) capped=(\d+) PCM=(\d+) fault=(\d+)$',text)
    check(len(end)==1,'actuator shutdown missing or repeated')
    events,capped,frames,fault=map(int,end[0])
    ids=list(range(1,min(events,24)+1))+list(range(100,events+1,100))
    check(not capped and not fault and [x['pulse'] for x in act[2:]]==ids and all(
        256<x['peak']<=32768 and 0<x['frames']<=frames and 55000<=x['elapsed_us']<=80000 and
        not x['status']&8 and not x['fault'] for x in act[2:]),'inconsistent actuator feedback')
    samples=records(text,'P1light')
    obs=light(text)
    check(obs and all(not a['requested'] for a in obs['native_capabilities']) and
          len(obs['requests'])==len(obs['readbacks'])==obs['matched'],'unverified ambient adjustment')
    covered=sum(x['near']==1 for x in samples if 'seq' in x)
    return dict(ambient=obs,covered_checkpoints=covered,actuator_registered=True,actuator_stopped=True,
        pcm_frames=frames,events=events,physical_feel_verified=False,automatic_stimulus=False,
        actuator_faults=fault,preference_changes=0)

def ready(info):
    return bool(info and info['actuator_registered'] and info['actuator_stopped'] and
        not info['actuator_faults'] and not info['automatic_stimulus'] and not info['preference_changes']
        and info['ambient']['high_quality_checkpoints']>0 and
        len(info['ambient']['requests'])==len(info['ambient']['readbacks'])==info['ambient']['matched'])
