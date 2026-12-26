"""Generate the display curve from a pinned Raphael device overlay, not a generic panel."""
import hashlib,os,subprocess,sys,stat
from pathlib import Path
from xml.etree import ElementTree
from snapshot import ROOT,check
from pack_ram import P
from ios_images import digest
from store_recovery import write_json
SOURCE=ROOT/'p1/src'
BOARD=P/'src/board-ref/lineage-raphael'
REV='2e8f89749ef3a8833b79c9a67733e192a903bd9e'
PATH='rro_overlays/FrameworkResOverlayDevice/res/values/config.xml'
SHA='fb8fef739151828f02ee7b7bb3c7d79be62b98657a9b0c9a9da92e6225e261be'
EXE=Path('bin/p1-light')
BIN=P/'out/probes/motion/p1-light'
JOB=SOURCE/'rc-light'
def curve():
    raw=(BOARD/PATH).read_bytes()
    check(hashlib.sha256(raw).hexdigest()==SHA and
          raw==subprocess.check_output(['git','-C',BOARD,'show',REV+':'+PATH]),'different Raphael curve')
    values={e.get('name'):[f.text for f in e] if len(e) else e.text for e in ElementTree.fromstring(raw)}
    arrays={'lux':['0']+values['config_autoBrightnessLevels'],'nits':values['config_autoBrightnessDisplayValuesNits'],
          'panel':values['config_screenBrightnessNits'],'backlight':values['config_screenBrightnessBacklight'],
          'up':values['config_dynamicHysteresisBrightLevels'],'down':values['config_dynamicHysteresisDarkLevels']}
    check(arrays['lux'][1:]==values['config_dynamicHysteresisLuxLevels'] and
          [len(x) for x in arrays.values()]==[17,17,68,68,17,17],'unexpected light table')
    for k in ('lux','nits','panel','backlight'):
        nums=list(map(float,arrays[k]))
        check(all(0<=a<b for a,b in zip(nums,nums[1:])),'not monotone: '+k)
    check(arrays['backlight'][-1]=='255','backlight scale')
    lines=['/* Generated from LineageOS device_xiaomi_raphael '+REV+'. */']
    for name,rows in arrays.items():
        lines.append('static const double p1_curve_'+name+'[]={'+','.join(rows)+'};')
    for name,key in [('warm','lightSensorWarmupTime'),('bright','autoBrightnessBrighteningLightDebounce'),
                     ('dark','autoBrightnessDarkeningLightDebounce')]:
        lines.append('#define P1_MS_'+name.upper()+' '+str(int(values['config_'+key]))+'u')
    return ('\n'.join(lines)+'\n').encode()
def generate():
    data=curve()
    (SOURCE/'p1-light-curve.h').write_bytes(data)
    write_json(ROOT/'evidence/p1/light-curve.json',dict(source='LineageOS/android_device_xiaomi_raphael',
        commit=REV,path=PATH,sha256=SHA,derived=hashlib.sha256(data).hexdigest(),lux_knots=17,panel_knots=68,
        manufacturer_calibration=False,device_tested=False))
import passive_loc
def validate(tree):
    from store_root import U
    f=tree/EXE
    check(tree==U/'root-device' and tree.resolve()==tree and f.resolve()==f and
          stat.S_IMODE(f.stat().st_mode)==0o755 and digest(f)==digest(BIN) and
          (tree/'etc/rc.jobs').read_bytes()==passive_loc.light_jobs(tree) and curve()==(SOURCE/'p1-light-curve.h').read_bytes() and
          all(k in f.read_bytes() for k in (b'kern.p1_light',b'P1light:',b'p1_slpi=10',b'kern.hakios.brightness_panel')),
          'light workload mismatch')
def stage(tree):
    from store_root import U
    check(tree==U/'root-device' and tree.resolve()==tree and (tree/'etc/rc.jobs').read_bytes()==
          (SOURCE/'rc-dual-dsp').read_bytes() and (tree/'bin/p1-motion').is_file(),'unverified base')
    f=tree/EXE
    with f.open('xb') as handle:handle.write(BIN.read_bytes())
    f.chmod(0o755)
    reader=os.environ.get('P1_GNSS_CLIENT')=='1'
    if reader:passive_loc.install(tree)
    (tree/'etc/rc.jobs').write_bytes(passive_loc.jobs(reader) if os.environ.get('P1_QUIET_LOC')=='1' else JOB.read_bytes())
    validate(tree)
if __name__=='__main__':
    os.umask(0o077)
    if len(sys.argv)==1:generate()
    elif len(sys.argv)==3 and sys.argv[1]=='--stage':stage(Path(sys.argv[2]).absolute())
    else:raise SystemExit(2)
