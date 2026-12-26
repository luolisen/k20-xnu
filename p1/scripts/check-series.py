#!/usr/bin/env python3
"""Reconstruct every patched file from the pinned Git tree and compare exact bytes."""
import os,re,json,subprocess,tempfile,hashlib
from pathlib import Path
from snapshot import ROOT,check
from pack_ram import S,P
BASE='56b4ec4368e3cdfc2131592796d379806f52b82d'
PATCHES=ROOT/'p1/patches'
COPY=('p1-inline.inc','p1-journal.inc','p1-power.h','p1-cache-map.h','p1-ufs-cache.inc','p1-lab-data.inc','p1-bus.inc','p1-rtc.inc','p1-pon.inc','p1-preview.inc','p1-store.inc','p1-store-media.inc','p1-file-bind.inc','p1-join.h')

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def replay(where,stop=None):
    series=sorted(PATCHES.glob('[0-9][0-9][0-9]-*.patch'))
    if stop is not None:series=[p for p in series if int(p.name.split('-')[0])<=stop]
    touched=set()
    for i,p in enumerate(series,1):
        check(p.name.startswith('%03d-'%i),'patch numbering: '+p.name)
        members=re.findall(r'^\+\+\+ b/([^\s]+)',p.read_text(),re.M)
        check(members,p.name)
        for name in members:
            check('..' not in Path(name).parts and not Path(name).is_absolute(),'unsafe path')
            if name in touched:continue
            f=where/name
            f.parent.mkdir(parents=True,exist_ok=True)
            f.write_bytes(subprocess.check_output(['git','-C',S,'show',BASE+':'+name]))
            if (S/name).stat().st_mode&0o100:f.chmod(0o700)
            touched.add(name)
        subprocess.run(['git','apply','--whitespace=nowarn',p],cwd=where,check=True)
    return series,touched

def main():
    check(subprocess.check_output(['git','-C',S,'rev-parse','HEAD']).decode().strip()==BASE,'base changed')
    with tempfile.TemporaryDirectory() as tmp:
        work=Path(tmp).resolve()
        series,touched=replay(work)
        staged=Path('/Volumes/K20P1Build/build')
        for name in sorted(touched):
            f=(staged if name=='userland/build.sh' else S)/name
            check(f.read_bytes()==(work/name).read_bytes(),'unrecorded change: '+name)
        for name in COPY:
            f=ROOT/'p1/src'/name
            check(f.read_bytes()==(S/'xnuloader'/name).read_bytes(),'loader include mismatch: '+name)
        check((ROOT/'p1/src/p1-power.h').read_bytes()==(S/'kernel/osfmk/arm64/p1-power.h').read_bytes(),'power ABI mismatch')
        kernel_includes=('p1-hall.inc','p1-gsi.inc','p1-position.h','p1-lift.inc','p1-lift-gates.inc','p1-stroke.h','p1-pilot.inc','p1-wake.inc','p1-oem-pwm.inc','p1-travel.h','p1-travel.inc','p1-front-position.h','p1-front-preview.inc','p1-front-press.h','p1-front-watch.inc','p1-wave.inc','p1-field.inc','p1-loopback.inc','p1-hall-watch.inc','p1-ring.h','p1-channels.inc','p1-ipa-data.inc','p1-registration.h','p1-pdc.h','p1-pdc.inc','p1-pdc-watch.inc','p1-input-owner.h','p1-packet.h','p1-rssi.h','p1-join.h','p1-slim.inc','p1-ngd.inc','p1-tavil.inc','p1-codec-reset.inc','p1-codec-vote.inc','p1-wcd.inc','p1-tavil-tables.h','p1-tavil-tx.h','p1-pcm.inc','p1-amic.inc','p1-mic-device.inc','p1-mic-ring.h','p1-rsn-audit.h','p1-nfc.inc','p1-nci.inc','p1-nq-power.inc','p1-nq-poll.inc','p1-nci-state.h','p1-slpi-layout.h','p1-slpi-image.h','p1-slpi-survey.inc','p1-slpi-start.inc','p1-slpi-proxy.inc','p1-slpi-memory.h','p1-ssc-wire.h','p1-ssc-client.inc','p1-srpc-layout.h','p1-srpc-wire.h','p1-srpc-dma.inc','p1-srpc-client.inc','p1-sreg.h','p1-sfile.h','p1-sfile-service.inc','p1-motion.h','p1-motion-report.h','p1-motion-kernel.inc','p1-dsp-pair.h','p1-sensor-edge.c','p1-light.h','p1-light-kernel.inc','p1-loc-wire.h','p1-loc.inc','p1-loc-extra.h','p1-loc-batch.h','p1-gnss.h','p1-gnss.inc','p1-erm-imu.h','p1-erm-sensor.inc','p1-erm-worker.inc')
        for name in kernel_includes:
            check((ROOT/'p1/src'/name).read_bytes()==(S/'kernel/bsd/dev'/name).read_bytes(),'kernel include mismatch: '+name)
        diff=subprocess.check_output(['git','-C',S,'diff','--name-only','HEAD','--']).decode().splitlines()
        extra=[name for name in diff if name not in touched and name!='xnu-deps/host/bin/mig']
        check(not extra,'untracked edits: '+str(extra))
        report=dict(base=BASE,patches={p.name:sha(p) for p in series},patched_files={name:sha(work/name) for name in sorted(touched)},
                    loader_includes={n:sha(ROOT/'p1/src'/n) for n in COPY},
                    kernel_includes={n:sha(ROOT/'p1/src'/n) for n in kernel_includes})
        (ROOT/'evidence/p1/patch-series.json').write_text(json.dumps(report,indent=2)+'\n')
        print('exact replay:',len(series),'patches,',len(touched),'tracked files,',len(COPY),'loader includes')
if __name__=='__main__':main()
