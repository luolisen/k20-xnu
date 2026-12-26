"""Verify detached store snapshots without sending any request to the phone."""
import argparse,hashlib,os,re
import bootline,dual_dsp_device,slpi_device,store_camera,store_live,store_package
from snapshot import ROOT,PRIVATE,check
from store_recovery import write_json
from sensor_rpc_device import fields
from ssc_device import NAMES

def progress(text):
    """Require increasing counts in one continuous window. No sums across USB reads."""
    dual_dsp_device.one(text,r'P1service: streaming=1 finite=0')
    check(not any(s in text for s in ('P1service: ticks=','P1pair: joined=','P1cm:','panic(cpu')),
          'not a running passive service')
    counts={};motion=[]
    keys='tick type service opened us sets copies seen sent nonzero corrected over stale errors'.split()
    pattern='P1hid: '+' '.join(k+(r'=(-?\d+)' if k=='us' else r'=(\d+)') for k in keys)
    for line in text.splitlines():
        if line.startswith('P1motion: tick='):
            row=fields(line,'P1motion','tick accel gyro mag light prox gcal mcal')
            check(not motion or (row['tick']>motion[-1]['tick'] and
                  all(row[k]>=motion[-1][k] for k in row)),'motion progress regressed')
            motion.append(row)
        if not line.startswith('P1hid: tick='):continue
        hit=re.fullmatch(pattern,line)
        check(hit,'incomplete live HID record')
        row=dict(zip(keys,map(int,hit.groups()),strict=True))
        # The first tick may precede the creation of the gyro or magnetometer.
        check(1<=row['type']<=3 and row['opened']<=row['service']<=1 and
              (row['service'] or not (row['sent'] or row['seen'])) and
              row['nonzero']<=row['sent']<=row['seen'] and row['corrected']<=row['sent']
              and row['errors']==0,'invalid live HID status')
        rows=counts.setdefault(NAMES[row['type']],[])
        check(not rows or (row['tick']>rows[-1]['tick'] and all(row[k]>=rows[-1][k]
              for k in ('seen','sent','nonzero','corrected','over','stale'))),'HID progress regressed')
        rows.append(row)
    check(len(motion)>=2 and len(counts)==3 and all(len(rows)>=2 and rows[-1]['service']==1 and
          rows[-1]['sent']>rows[0]['sent'] and motion[-1][k]>motion[0][k]
          for k,rows in counts.items()),'no demonstrated progress on all three streams')
    return dict(first=motion[0],last=motion[-1],hid_last={k:r[-1] for k,r in counts.items()},
                checkpoints=len(motion),hid_checkpoints={k:len(r) for k,r in counts.items()})

def live(run):
    check(re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',run),'invalid run')
    d=PRIVATE/'runs'/run
    check(d.resolve()==d and d.is_dir() and (d/'detached').is_file() and not any(
          (d/f).exists() for f in ('interactive','request-stop','kernel.log','ios.xnup')),
          'expected a detached local boot')
    package=(d/'installed-package').read_text().strip()
    base,meta=store_package.verify(package,False)
    check(meta.get('motion') is True,'missing motion profile')
    facts=store_live.summary(d)
    store_live.verify_start(facts)
    check(facts['no_host_payload'] and facts['device_name']['preserved'] and
          all(facts[k] for k in ('audio_sink','audio_apr','bt','bt_transport','en0','sim_ready')) and
          not (facts['automatic_tone'] or facts['audio_fault'] or facts['camera']['fault']),
          'incomplete local device startup')
    files=sorted(d.glob('live-*.log'),key=lambda p:int(p.stem[5:]))
    check(files and all(f.is_file() and f.resolve()==f for f in files),'missing local snapshots')
    raw,omitted=slpi_device.continuous(files)
    line=bootline.observed((base/'args.txt').read_text().strip(),files[-1].read_bytes())
    text=raw[:raw.rfind(b'\n')+1].decode('utf8','replace').replace('\r','')
    info=progress(text)
    av=store_camera.av_runtime(text)
    check(store_camera.av_ready(av) and facts['camera']['rear_registered'] and
          facts['camera']['tuning_loaded'] and facts['gl_samples'] and
          not any(errors for _,errors in facts['gl_samples']),'missing AV or graphics progress')
    report=dict(run=d.name,package=package,installed=True,bootline=line,counter=facts['data'][1],
        gl_last=facts['gl_samples'][-1],av=av,service=info,files=len(files),omitted=omitted,
        bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest(),last_snapshot_seconds=int(files[-1].stem[5:]),
        scope='Local startup through last snapshot only. No shutdown or user-facing recording test.')
    write_json(ROOT/f'evidence/p1/store-motion-live-{d.name}.json',report)
    print('local desktop',d.name,'counter',report['counter'],'HID sent',
          [v['sent'] for v in info['hid_last'].values()],'GL',report['gl_last'])

if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('run')
    live(ap.parse_args().run)
