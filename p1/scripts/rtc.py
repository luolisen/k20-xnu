"""Bind the PM8150 read-only RTC to this board. Never set the PMIC clock."""
from pathlib import Path
import hashlib,json,time,subprocess,os,fcntl,statistics
from snapshot import PRIVATE,ROOT,check,adbtext,identity
from board import parse,cells,P
from lab_volume import ensure_private
from ios_images import digest
import ram
CLOCK=PRIVATE/'rtc'
DT='/soc/qcom,spmi@c440000'
PM=DT+'/qcom,pm8150@0'
RTC=PM+'/qcom,pm8150_rtc'
REV='663db50e195a8a54c8565ac4ab0c6d9ba7d80db0'
FILES={'drivers/rtc/qpnp-rtc.c':'6792d288753f09affbb529b0071d199e82006c6f036a8b783f602775f3cc0002',
       'drivers/spmi/spmi-pmic-arb.c':'c13754a4e64566ad8b1d88233909e970c45294ba73cf08f495fb7241287ae262'}
def reference():
    for src,sha in FILES.items():
        f=P/'src/board-ref'/Path(src).name
        if not f.exists():
            f.parent.mkdir(parents=True,exist_ok=True)
            url='https://raw.githubusercontent.com/MiCode/Xiaomi_Kernel_OpenSource/'+REV+'/'+src
            b=subprocess.check_output(['curl','-fsSL','--max-time','60',url])
            check(hashlib.sha256(b).hexdigest()==sha,'unexpected reference')
            with f.open('xb') as out:out.write(b)
        check(not f.is_symlink() and digest(f)==sha,'board source changed')
    blob=ram.PRE/'live.dtb'
    check(digest(blob)==json.loads((ram.PRE/'snapshot.json').read_text())['files']['live.dtb']['sha256'],'unverified DT')
    tree=parse(blob.read_bytes())
    s=tree[DT]
    check(s['compatible']==b'qcom,spmi-pmic-arb\0' and s['reg-names'].split(b'\0')[:-1]==[b'core',b'chnls',b'obsrvr',b'intr',b'cnfg'],'arbiter names')
    reg=cells(s['reg'])
    check(reg[0:2]==[0xc440000,0x1100] and reg[4:6]==[0xe600000,0x100000] and reg[8:]==[0xc40a000,0x26000] and
          cells(s['qcom,ee'])==[0] and cells(tree[PM]['reg'])==[0,0],'SPMI route')
    check(tree[RTC]['compatible']==b'qcom,qpnp-rtc\0' and cells(tree[RTC+'/qcom,pm8150_rtc_rw@6000']['reg'])==[0x6000,256],
          'unexpected RTC')
    for k in (DT,PM,RTC,RTC+'/qcom,pm8150_rtc_rw@6000'):
        check(tree[k].get('status',b'okay\0') in (b'okay\0',b'ok\0'),'disabled device')
    return dict(driver_tree='https://github.com/MiCode/Xiaomi_Kernel_OpenSource/tree/'+REV,sha256=FILES,
                spmi_v5_live_dt=True,rtc_peripheral=0x60,ee=0,read_only=True)
def read():
    before=time.time()
    value=int(adbtext('cat /sys/class/rtc/rtc0/since_epoch'))
    after=time.time()
    check(0<=after-before<0.5 and 0<value<2**32,'RTC sample')
    return value,before,after
def capture():
    ensure_private();ram.android_preflight()
    rec=reference()
    check(adbtext('readlink -f /sys/class/rtc/rtc0/device/of_node')=='/sys/firmware/devicetree/base'+RTC,'RTC backing device')
    check(adbtext('cat /sys/class/rtc/rtc0/name').startswith('qcom,qpnp-rtc '),'RTC driver')
    check(abs(int(adbtext('date +%s'))-int(time.time()))<=8,'host or Android time inconsistent')
    points=[];start=time.monotonic();last,a,b=read()
    while time.monotonic()-start<6 and len(points)<3:
        cur,now,end=read()
        if cur==last+1 and end-a<0.3:points.append((cur,(end+a)/2-cur,end-a))
        check(last<=cur<=last+1,'RTC moved backwards or jumped')
        last,a,b=cur,now,end
        time.sleep(.035)
    check(len(points)==3 and max(x[1] for x in points)-min(x[1] for x in points)<.25,'RTC instability')
    off=round(statistics.median(x[1] for x in points))
    check(0<=off<=2**32-1 and abs(last+off-time.time())<2,'calibration failure')
    CLOCK.mkdir(mode=0o700,exist_ok=True)
    check(CLOCK.resolve()==CLOCK and CLOCK.stat().st_uid==os.getuid() and not CLOCK.stat().st_mode&0o077,'RTC directory')
    check(identity()==(ram.PRE/'.target').read_text(),'phone changed')
    rec.update(transition_samples=len(points),worst_bracket_ms=round(max(x[2] for x in points)*1000,2),source='Android rtc0 with Mac UTC')
    d=dict(**rec,source_id=(ram.PRE/'.target').read_text(),raw=last,offset=off,observed=time.time())
    with (CLOCK/('sample-%d.json'%d['observed'])).open('x') as f:json.dump(d,f,indent=2);f.flush();os.fsync(f.fileno())
    (ROOT/'evidence/p1/rtc-reference.json').write_text(json.dumps(rec,indent=2)+'\n')
    ram.log('RTC three consecutive seconds verified, max uncertainty bracket ms',rec['worst_bracket_ms'])
    return d
def calibrated():
    reference()
    p=sorted(CLOCK.glob('sample-*.json'))[-1]
    check(p.resolve()==p and not p.stat().st_mode&0o077 and p.stat().st_uid==os.getuid(),'private RTC sample')
    d=json.loads(p.read_text())
    check(d['source_id']==(ram.PRE/'.target').read_text() and 0<d['raw']<2**32 and 0<=d['offset']<2**32 and
          abs(d['raw']+d['offset']-d['observed'])<2 and d['transition_samples']==3,'calibration inconsistent')
    return 'p1rtc=%d,%d'%(d['raw'],d['offset'])
if __name__=='__main__':
    lock=(PRIVATE/'ram.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    capture();calibrated()
