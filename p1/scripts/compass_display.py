"""Corroborate 20F66 Compass text and the red north marker on private scanouts.
Keep only agreement, dimensions and hashes. This does not establish true north.
"""
import argparse,json,math,os,re,subprocess,tempfile
from pathlib import Path
from snapshot import ROOT,PRIVATE,check
from ios_images import digest
from store_recovery import write_json

def compare(label,x,y):
    m=re.fullmatch(r'([0-9]{1,3}) ([NSEW]{1,2})',label)
    check(m and int(m[1])<360,'invalid heading label')
    angle=int(m[1])
    # Measured 1080x2340 Compass layout, in pixel coordinates from top left.
    dx,dy=540-x,916-y
    check(382<=math.hypot(dx,dy)<=405,'red marker outside the dial')
    # The UI truncates the label, while the rose has sub-degree precision.
    # A displayed 337 can cross 337.5 on the dial. Only accept the adjoining
    # sector when the measured red marker actually lies across that boundary.
    dial=math.degrees(math.atan2(dx,dy))%360
    def sector(a):return ('N','NE','E','SE','S','SW','W','NW')[int((a+22.5)//45)%8]
    check(m[2]==sector(angle) or (angle<=dial<angle+1 and m[2]==sector(dial)),
          'cardinal label disagrees with degrees and marker')
    delta=abs(math.remainder(dial-angle,360))
    check(delta<=1.5,'dial and OCR disagree')
    return round(delta*100)

def review(tool,frame):
    before=digest(frame)
    label=subprocess.check_output([tool,frame],text=True,timeout=55).strip()
    pixels=subprocess.check_output(['ffmpeg','-v','error','-nostdin','-i',frame,
        '-frames:v','1','-f','rawvideo','-pix_fmt','rgb24','-'],timeout=8)
    check(len(pixels)==1080*2340*3 and before==digest(frame),'different scanout')
    n=sx=sy=0
    for index in range(450*1080,1380*1080):
        offset=3*index
        if pixels[offset]>190 and pixels[offset+1]<64 and pixels[offset+2]<64:
            sx+=index%1080;sy+=index//1080;n+=1
    check(420<=n<=720,'unexpected marker size')
    delta=compare(label,sx/n,sy/n)
    return dict(sha256=before,red_pixels=n,label_read=True,dial_matches_label=True,
                difference_centidegrees=delta)

def report(number):
    import slpi_device
    check(0<number<=999,'trial id')
    evidence=ROOT/'evidence/p1'
    run=json.loads((evidence/f'ios-{number}.json').read_bytes())
    sensor=slpi_device.report(number)
    c=sensor['compass'];last=c['last_delivery']
    check(run['run']==sensor['run'] and run['springboard_finished'] and sensor['clean_link'] and
          c['request']['requested'] and c['adapter']==dict(ready=1,uid=501) and c['launchd_spawns']==1 and
          c['magnetic_data_read'] and not c['known_fault_records'] and last['distinct']>1 and not last['io']
          and c['last_reads']['consumed']==last['tick'],'unverified application')
    d=PRIVATE/'runs'/sensor['run']
    frames=sorted(d.glob('screen-user-*.png'))
    check(d.resolve()==d and len(frames)==run['screens_received'] and frames and
          all(f.resolve()==f and f.stat().st_nlink==1 and re.fullmatch(r'screen-user-\d{12}\.png',f.name) for f in frames),
          'unknown display input')
    with tempfile.TemporaryDirectory() as tmp:
        tool=Path(tmp)/'compass-readout'
        src=ROOT/'p1/src/compass-readout.swift'
        subprocess.run(['xcrun','swiftc','-O',src,'-o',tool],check=True)
        checks=[review(tool,f) for f in frames]
    data=dict(trial=number,run=sensor['run'],kernel_sha256=sensor['kernel_sha256'],
        root_sha256=sensor['root_sha256'],coverage_sha256=sensor['coverage']['sha256'],width=1080,height=2340,
        recognizer_source=digest(src),review='macOS Vision fast and red north-marker centroid',screens=checks,
        app_heading_reads=c['last_reads']['heading'],distinct_sensor_times=last['distinct'],
        heading_display_verified=True,absolute_bearing_verified=False,rotation_tested=False)
    write_json(evidence/f'compass-display-{number}.json',data)
    return data

if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('number',type=int)
    print(json.dumps(report(ap.parse_args().number),indent=2))
