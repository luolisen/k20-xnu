"""Identify the actual AKM09970, its board resources and per-unit calibration.
Export only structural facts. Keep positions, thresholds and raw readings private.
No sensor power-up, motor or calibration request is issued by this helper.
"""
from pathlib import Path
import argparse,subprocess,struct,re,json,hashlib,secrets,os
from snapshot import check,PRIVATE,ROOT,save,adb,adbtext,identity
import board_refs as refs,board,ram,store_recovery as media,local_cache as cache
from ios_images import digest
D=PRIVATE/'front-motor'
TABLE='/mnt/vendor/persist/sensors/hall_calidata.txt'
BOARDS=refs.P/'src/board-ref'/refs.REV
FW={'mi.motor.daemon.so':'e2bfeff97e51870f9b02011c941eacd065f2e5e889cd5226b97bd921be8a4b78',
    'libmivendor_module_hall.so':'24d90db7a97a07470a5d2a41741ccfd8a209f0e2aa944f3d19ffe6ba7585e343',
    'libmivendor_module_motor.so':'a894a8d433717f5b1a745ac59472c8a603819e60a091ce428456102617d8211b'}
def table(b):
    lines=b.decode('ascii').splitlines()
    check(len(lines)==11,'unexpected calibration layout')
    num=r'([+-]?[0-9]+[.][0-9]+)'
    out=[]
    for i,v in enumerate(lines):
        tag='pos : '+num+', ' if i<10 else 'trigger : '
        m=re.fullmatch(tag+r'mag \(uT\) : '+', '.join([num]*3),v)
        check(m,'malformed hall record')
        row=list(map(float,m.groups()))
        check(all(q.is_integer() and -32768<=q<32768 for q in row) and (i==10 or row[0]==i),'bad hall calibration')
        out.append(tuple(map(int,row[-3:])))
    check(len(set(out[:10]))==10 and all(any(x) for x in out[:10]),'degenerate calibration')
    return out
def config():
    p=ram.PRE/'live.dtb'
    check(digest(p)==json.loads((ram.PRE/'snapshot.json').read_text())['files']['live.dtb']['sha256'],'changed DT')
    tree=board.parse(p.read_bytes());cells=board.cells
    ph={cells(v['phandle'])[0]:k for k,v in tree.items() if 'phandle' in v}
    path='/soc/i2c@890000/akm09970@c'
    n=tree[path];bus=tree[path.rsplit('/',1)[0]]
    check(n['compatible']==b'akm,akm09970\0' and n['status']==b'ok\0' and cells(n['reg'])==[12] and
          cells(n['akm,measure-freq-hz'])==[100] and cells(bus['reg'])==[0x890000,0x4000] and
          bus['status']==b'ok\0' and bus['compatible']==b'qcom,i2c-geni\0','wrong magnetometer')
    gpio=tree['/soc/pinctrl@03000000'];ctl=cells(gpio['phandle'])[0]
    check(cells(n['akm,gpio-reset'])==[ctl,11,0] and cells(n['akm,gpio-irq'])==[ctl,27,0] and
          cells(gpio['reg'])[0]==0x3000000,'pin layout changed')
    mux=tree[ph[cells(bus['pinctrl-0'])[0]]+'/mux']
    check(mux['pins']==b'gpio51\0gpio52\0' and mux['function']==b'qup4\0','wrong I2C pins')
    rp=ph[cells(n['vdd-supply'])[0]];rail=tree[rp];parent=tree[rp.rsplit('/',1)[0]]
    check(parent['qcom,resource-name']==b'ldoc8\0' and parent['compatible']==b'qcom,rpmh-xob-regulator\0' and
          rail['regulator-name']==b'pm8150l_l8\0' and cells(rail['regulator-min-microvolt'])==[1800000] and
          cells(rail['regulator-max-microvolt'])==[1800000],'different sensor supply')
    src=refs.source('drivers/misc/akm09970.c').read_text()
    pin=refs.source('drivers/pinctrl/qcom/pinctrl-sm8150.c').read_text()
    reg=refs.source('drivers/regulator/rpmh-regulator.c').read_text()
    header=refs.source('include/uapi/linux/akm09970.h').read_text()
    check('"akm,gpio-reset"' in src and '"akm,gpio-irq"' in src and 'gpio_to_irq(c_ctrl->gpio_irq)' in src and
          'gpio_request_one(c_ctrl->gpio_reset, GPIOF_OUT_INIT_LOW' in src and
          'AKM_IOC_GET_SENSEDATA' in header and 'AKM_PRIVATE + 4' in header,'driver binding')
    check(re.search(r'REG_XOB_ENABLE\s+= RPMH_REGULATOR_REG_VRM_ENABLE',reg) and
          re.search(r'REG_VRM_ENABLE\s+= 1,',reg),'XOB index')
    addresses={}
    for k,tile in ((11,'NORTH'),(27,'EAST'),(51,'SOUTH'),(52,'SOUTH')):
        check(f'PINGROUP({k}, {tile},' in pin and '#define REG_SIZE 0x1000' in pin and
              '.ctl_reg = base + REG_SIZE * id' in pin,'TLMM binding')
        base=int(re.search('#define '+tile+r'\s+(0x[0-9a-fA-F]+)',pin)[1],16)
        addresses[str(k)]=hex(cells(gpio['reg'])[0]+base+k*4096)
    a=json.loads((D/'android.json').read_text())
    check(a['dt']=='/sys/firmware/devicetree/base'+path and a['chip_rev']=='48,c0' and a['driver']=='/sys/bus/i2c/drivers/akm09970','different kernel driver')
    for k,v in FW.items():check(digest(D/k)==v,'changed manufacturer module')
    evidence=[]
    for name,file in [('inspect-elf-notes','mi.motor.daemon.so'),('hall-elf','libmivendor_module_hall.so')]:
        el=json.loads((D/(name+'.json')).read_text())
        check(el['normalized_result']['machine']==183 and el['normalized_result']['artifact']['sha256']==FW[file],'different ELF')
        evidence.append(el['evidence_id'])
    cal=json.loads((D/'calibration.json').read_text());data=(D/'hall_calidata.txt').read_bytes()
    check(cal['source']==TABLE and cal['sha256']==hashlib.sha256(data).hexdigest() and cal['bytes']==len(data),'changed calibration')
    rows=table(data)
    doc=dict(reference='https://github.com/MiCode/Xiaomi_Kernel_OpenSource/tree/'+refs.REV,chip='AKM09970',android_id='48,c0',
             gpio_physical=addresses,reset_gpio=11,irq_gpio=27,i2c_pins=[51,52],address=12,ldoc8_mv=1800,xob_enable_index=1,
             board_dt_and_driver=True,position_rows=10,trigger_rows=1,private_table_verified=True,driver_modules=FW,
             rea_elf_notes=evidence,llvm_static_review=dict(hall_ioctl='hall_poll_thread+0xc0, GET_SENSEDATA 0x800b4d71',
             raw_axes='mi.motor.daemon data_process_func, 0x5234..0x5290, big endian pairs at offsets 2, 4, 6',
             top='0x52e4..0x5340, signed axes, position 9',home='0x5818..0x5854, signed axes, position 0'),
             motor_exercised=False,live_position_verified=False)
    media.write_json(ROOT/'evidence/p1/hall-inputs.json',doc)
    return rows
def cached():
    lock=media.scoped();cache.setup()
    rows=config()
    check(adbtext('cat /sys/class/akm/akm09970/chip_rev')=='48,c0' and
          adbtext('sha256sum '+TABLE).split()[0]==digest(D/'hall_calidata.txt'),'different hall unit')
    irqs=adbtext('grep -i akm09970 /proc/interrupts')
    check(re.search(r'\b27\s+Edge\s+akm09970_irq',irqs),'unverified interrupt line')
    out=refs.P/'out/probes/android-hall'
    ndk=(refs.P/'tools/bin/ld.lld').resolve().parent
    subprocess.run([ndk/'aarch64-linux-android34-clang','-static','-I',BOARDS/'include','-Wall','-Wextra','-Werror','-O2',
        ROOT/'p1/src/android-hall.c','-o',out],check=True)
    name=cache.REMOTE+'/hall-'+secrets.token_hex(10)
    with out.open('rb') as f:cache.shell(f'umask 077; set -C; cat > {name} && chmod 700 {name}',stdin=f)
    try:
        check(cache.shell(f'sha256sum {name}').split()[0]==digest(out),'changed hall observer')
        raw=cache.shell(name)
    finally:cache.shell(f'rm -f {name}')
    samples=[]
    for line in raw.splitlines():
        check(re.fullmatch('[0-9]+ [0-9]+ [0-9]+ [a-f0-9]{16}',line),'bad reading')
        smr,hz,active,raw=line.split();b=bytes.fromhex(raw)
        pt=struct.unpack('>hhh',b[2:]);ds=[sum((x-y)**2 for x,y in zip(pt,r)) for r in rows[:10]]
        ok=not (b[0]&1 or b[1]&0x82) and bool(b[1]&1) and any(pt)
        samples.append(dict(smr=int(smr),hz=int(hz),active=int(active),raw=b.hex(),valid_flags=ok,nearest=ds.index(min(ds)) if ok else None))
    check(len(samples)==4,'sample count')
    stamp=media.stamp();media.write_json(D/('cached-'+stamp+'.json'),samples)
    info=dict(run=stamp,irq_gpio=27,android_cache_only=True,samples=len(samples),valid_flags=sum(s['valid_flags'] for s in samples),
        read_only_ioctl=True,motor_command=False,power_or_mode_change=False,freshness_verified=False,
        nearest_indices=[s['nearest'] for s in samples],different_samples=len({s['raw'] for s in samples}))
    media.write_json(ROOT/f'evidence/p1/hall-cached-{stamp}.json',info)
    print(info)
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--cached',action='store_true')
    if ap.parse_args().cached:cached()
    else:print('verified calibration entries',len(config()))
