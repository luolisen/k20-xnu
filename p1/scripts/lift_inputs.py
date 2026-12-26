"""Verify Raphael motor/Hall provenance. Export a calibration packet only to a local diagnostic root."""
import hashlib,json,re,struct,zlib
from pathlib import Path
from snapshot import ROOT,PRIVATE,check
import board,board_refs as refs,ram,hall_inputs as hall
from ios_images import digest
from store_recovery import write_json
C=Path('/Volumes/K20P1Build/build/userland')
REST='20261219T210253Z'
HEADER=b'RPHALL01'
NAME='raphael-hall.bin'
CAL='297949145a88d48deda81f6aab5bb848f6660cee1d01579c54c1fb7166083393'
def provenance():
    tree=board.parse((ram.PRE/'live.dtb').read_bytes())
    motor=tree['/soc/ti,drv8846@0']
    pin=tree['/soc/pinctrl@03000000'];c=board.cells
    settings={'rampup-pwm-period-ns':625000,'high-pwm-period-ns':52083,'rampdown-pwm-period-ns':625000,
              'rampup-duration-ms':50,'high-duration-ms':720,'rampdown-duration-ms':50,'step-mode':2}
    for k,value in settings.items():check(c(motor['motor,'+k])==[value],'wrong motor setting '+k)
    spec=refs.source('drivers/pinctrl/qcom/pinctrl-sm8150.c').read_text()
    addresses=[]
    for name,num in [('mode0',21),('mode1',33),('sleep',35),('dir',9),('pwren',130)]:
        check(c(motor['motor,gpio-'+name])==c(pin['phandle'])+[num,0],'motor GPIO '+name)
        tile=re.search(r'PINGROUP\('+str(num)+r', (\w+),',spec)[1]
        base=int(re.search('#define '+tile+r'\s+(0x[0-9a-fA-F]+)',spec)[1],16)
        addresses.append(c(pin['reg'])[0]+base+num*4096)
    source=(refs.P/'src/raphael/kernel/bsd/dev/hakios.raphael-motor.h').read_text()
    pins=re.search(r'const uint32_t physical\[\] = \{([^}]+)',source)[1]
    check([int(k,16) for k in pins.split(',')]==addresses,'unexpected driver motor pins')
    lpg=tree['/soc/qcom,spmi@c440000/qcom,pm8150l@5/qcom,pwms@bc00']
    check(c(motor['pwms'])==c(lpg['phandle'])+[1,1000000] and c(lpg['reg'])==[0xbc00,0x200] and
          lpg['compatible']==b'qcom,pwm-lpg\0','PWM supplier')
    linux=refs.source('drivers/misc/drv8846.c').read_text()
    check('duration_ms += DELTAMS' in linux and '(dir == UP) ? 0 : 1' in linux and
          re.search(r'#define DELTAMS\s+5\b',refs.source('include/uapi/misc/drv8846.h').read_text()),'motor direction or duration')
    evidence={}
    for name,key,funcs in [
        ('mi.motor.daemon.so','mi.motor.daemon.so',{'data_process_func':'0x4d84','module_pop_up':'0x4898','module_fall_down':'0x4c80'}),
        ('libmivendor_module_motor.so','libmivendor_module_motor.so',{'module_motor_pop_up':'0x2548','module_motor_retract':'0x25cc'}),
        ('libmivendor_module_hall.so','libmivendor_module_hall.so',{'hall_poll_thread':'0x2014'}),
        ('libmivendor_module_calibration.so','cal',{'calibration_check_bottom_position':'0x4fc0','calibration_check_top_position':'0x51d4'})]:
        doc=json.loads((hall.D/(key+'.exports.json')).read_text());norm=doc['normalized_result']
        check(norm['architecture']=='arm64' and norm['artifact']['sha256']==digest(hall.D/name)==hall.FW.get(name,CAL),
              'invalid motor artifact')
        exports={x['name']:x['value'] for x in norm['exports'] if x['type']=='function'}
        check(all(exports.get(k)==v for k,v in funcs.items()),'missing motor entry point')
        evidence[name]=dict(evidence_id=doc['evidence_id'],functions=funcs)
    return dict(verified_motor_gpio_addresses=[hex(x) for x in addresses],settings=settings,linux_revision=refs.REV,
                static_exports=evidence,observed_retracted_run=REST,calibration_rows=10,
                static_review='Driver and ELF entry points only. No motion or physical endpoint inferred.')
def packet():
    rows=hall.config()[:10]
    facts=json.loads((ROOT/'evidence/p1/ios-36.json').read_text())
    proof=facts['hall']
    check(facts['run']==REST and proof['valid_sequence'] and proof['restored'] and not proof['motor_command'] and
          proof['samples']==8 and proof['powerdown'],'wrong rest reference')
    raw=(PRIVATE/'runs'/REST/'kernel.log').read_bytes()
    data=[tuple(map(int,m)) for m in re.findall(rb'p1hall-private: index=(\d+) ms=(\d+) xyz=(-?\d+),(-?\d+),(-?\d+)',raw)]
    check([a for a,*_ in data]==list(range(8)) and [b for _,b,*_ in data]==proof['stamps_ms'],'invalid stationary sample set')
    home=tuple(round(sum(axis)/len(data)) for axis in list(zip(*data))[2:])
    def d(x,y):return sum((a-b)**2 for a,b in zip(x,y))
    step=min(d(a,b) for a,b in zip(rows,rows[1:]))
    check(step>0 and all(d(x,home)*64<step for _,_,*x in data) and
          16*d(home,rows[0])<9*step and all(d(home,q)>step for q in rows[2:]),'invalid home cluster')
    body=HEADER+b''.join(struct.pack('<3h',*row) for row in rows+[home])
    return body+struct.pack('<I',zlib.crc32(body))
def prepare(path):
    data=packet();record=provenance()
    check(path==C/'root-device/fw' and path.resolve()==path and path.is_dir(),'only the private local development root')
    out=path/NAME
    with out.open('xb') as f:f.write(data)
    out.chmod(0o600)
    check(out.read_bytes()==data,'calibration packet readback')
    write_json(ROOT/'evidence/p1/lift-inputs.json',record)
    print('AKM09970 program input bound to the original 10 positions and 8 stationary measurements')
def verify():
    check((C/'root-device/fw'/NAME).read_bytes()==packet(),'wrong diagnostic calibration')
    check(json.loads((ROOT/'evidence/p1/lift-inputs.json').read_text())==provenance(),'motor input drift')
def check_gate_inputs():
    source=json.loads((ROOT/'evidence/p1/ios-49.json').read_text())
    check(source['hall']['stationary_passed'] and source['hall']['stationary']['idle_after'] and
          source['returned_store']['installed_slot_verified'] and not source['kernel_panic_in_received_log'],
          'stationary feedback proof required')
    t=board.parse((ram.PRE/'live.dtb').read_bytes());c=board.cells
    paths={c(v['phandle'])[0]:k for k,v in t.items() if 'phandle' in v}
    path='/soc/qcom,spmi@c440000/qcom,pm8150l@4/pinctrl@c000'
    alt,gpio=[paths[n] for n in c(t['/soc/ti,drv8846@0']['pinctrl-0'])]
    pin=t[alt]
    check(alt==path+'/pwm_out_gpio10/pwm_out_gpio10_default' and c(t[path]['reg'])==[0xc000,0xc00] and
          pin['pins']==b'gpio10\0' and pin['function']==b'func1\0' and c(pin['power-source'])==[1] and
          c(pin['qcom,drive-strength'])==[3] and all(pin[k]==b'' for k in ('bias-disable','output-low','drive-push-pull')),
          'GPIO10 function or power domain')
    mux=t[gpio+'/mux']
    check(mux['function']==b'gpio\0' and set(mux['pins'].strip(b'\0').split(b'\0'))==
          {b'gpio9',b'gpio21',b'gpio33',b'gpio35',b'gpio130'},'motor GPIO mux')
    names=['drivers/pwm/pwm-qti-lpg.c','drivers/pinctrl/qcom/pinctrl-spmi-gpio.c']
    pwm,pmic=[refs.source(p).read_text() for p in names]
    def defs(src,values):
        for key,val in values.items():
            m=re.search(r'^#define\s+'+key+r'\s+(0x[0-9a-fA-F]+|[0-9]+)\s*$',src,re.M)
            check(m and int(m[1],0)==val,'unconfirmed field '+key)
    defs(pwm,dict(SUBTYPE_PWM=11,REG_SIZE_PER_LPG=256,LPG_PWM_SIZE_PWM_SHIFT=2,
                  LPG_PWM_FREQ_PREDIV_SHIFT=5,**{'REG_LPG_'+k:0x40+i for i,k in enumerate((
                  'PATTERN_CONFIG','PWM_SIZE_CLK','PWM_FREQ_PREDIV_CLK','PWM_TYPE_CONFIG',
                  'PWM_VALUE_LSB','PWM_VALUE_MSB','ENABLE_CONTROL','PWM_SYNC'))}))
    defs(pmic,dict(PMIC_GPIO_MODE_DIGITAL_OUTPUT=1,PMIC_GPIO_PULL_DISABLE=5,PMIC_GPIO_PHYSICAL_OFFSET=1,
              PMIC_GPIO_SUBTYPE_GPIO_MV=17,PMIC_GPIO_REG_MASTER_EN_SHIFT=7,
              **{'PMIC_GPIO_REG_'+k:0x40+i for i,k in enumerate(('MODE_CTL','DIG_VIN_CTL','DIG_PULL_CTL',
                    'DIG_IN_CTL','LV_MV_DIG_OUT_SOURCE_CTL','DIG_OUT_CTL','EN_CTL'))}))
    check('pwm_clk_idx += 1;' in pwm and all(k in pwm for k in ('{6, 9}','{1024, 32768, 19200000}','{1, 3, 5, 6}'))
          and re.search(r'PMIC_GPIO_FUNC_INDEX_NORMAL,\s+PMIC_GPIO_FUNC_INDEX_PAIRED,\s+PMIC_GPIO_FUNC_INDEX_FUNC1,',pmic),
          'divider, clock or source selector mismatch')
    record=dict(source_revision=refs.REV,linux_git_blobs={k:refs.FILES[k] for k in names},
                stationary_trial=source['run'],pwm_gpio=10,pwm_function='func1',pmic='pm8150l',
                driver='drv8846',motion_commanded=False)
    write_json(ROOT/'evidence/p1/lift-pwm-inputs.json',record)
    return record
if __name__=='__main__':
    import sys
    if len(sys.argv)==2:prepare(Path(sys.argv[1]).resolve())
    else:verify()

def check_pilot_inputs():
    """Gate the RAM-only pilot on this unit's signed-axis, PWM, and shutdown record."""
    from ios_images import verified
    result=json.loads((ROOT/'evidence/p1/ios-50.json').read_text())
    g=result['hall']
    check(result['run']=='20261219T223543Z' and result['returned_store']['installed_slot_verified'] and
          result['complete_final_log'] and not result['kernel_panic_in_received_log'] and
          g['gated_passed'] and g['stationary_passed'] and not g['motor_command'] and
          g['stationary']['span_q10']<=12 and g['gated_pwm']['elapsed_ms']==20 and
          digest(verified('root-device'))==result['root_sha256'],'pilot requires isolated PWM and unchanged calibration root')
    dt=provenance()
    check(dt['settings']['step-mode']==2 and dt['settings']['rampup-duration-ms']==50,'pilot waveform')
    src=refs.source('drivers/misc/drv8846.c').read_text()
    hdr=refs.source('include/uapi/misc/drv8846.h').read_text()
    check(all(k in src for k in ('gpio_mode0, (mctrl->step_mode & 0x01)',
          'gpio_mode1, (mctrl->step_mode & 0x02)','gpio_dir, (dir == UP) ? 0 : 1',
          'gpio_pwren, 1)','gpio_sleep, 1)','gpio_sleep, 0)')) and
          all(re.search(r'^#define\s+'+k+r'\s+'+v+r'\s*$',hdr,re.M) for k,v in [('UP','1'),('DOWN','0')]),
          'unverified DRV8846 polarity or mode')
    raw=(PRIVATE/'runs'/result['run']/'kernel.log').read_bytes()
    check(b'p1guard: gates=1 route=1 slow=1 fast=1 cancel=1 expiry=1 ms=20 off=1 restored=1 ok=1 motor=0' in raw and
          b'raphael-motor: requested period=625000 actual=640000 ns configured=1' in raw,'missing gate records')
    return True

def pilot_result(text):
    """Return aggregate relative coordinates only. Reject missing or contradictory logs."""
    fields=('timers ready base peak away back phase trip off down clean restored ok motor').split()
    ends=set(re.findall(r'p1pilot: timers=(\d+) ready=(\d+) base=(\d+) peak=(\d+) away=(\d+) back=(\d+) phase=(\d+) trip=(\d+) off=(\d+) down=(\d+) clean=(\d+) restored=(\d+) ok=(\d+) motor=(\d+)',text))
    legs=set(re.findall(r'p1pilot: leg=([01]) armed=(\d+) command=(\d+) n=(\d+) ms=(\d+) off=(\d+) q=(\d+),(\d+),(\d+),(\d+)',text))
    if len(ends)!=1 or len(legs)!=2 or {k[0] for k in legs}!={'0','1'}:
        return dict(complete=False,passed=False,motor_command=False if 'p1pilot: rejected before motion motor=0' in text and not ends and not legs else None)
    row=dict(zip(fields,map(int,next(iter(ends)))))
    passed=all(row[k]==1 for k in ('timers','ready','off','down','clean','restored','ok','motor'))
    passed=passed and row['trip']==0 and row['phase']==5 and 256<=row['base']<=768
    readings=[]
    base=row['base']
    for raw in sorted(legs):
        index,armed,cmd,n,ms,off,*samples=map(int,raw)
        passed=passed and armed==cmd==off==1 and 1<=n<=4 and 0<ms<=48 and not any(samples[n:]) and all(
            base-24<=v<=base+144 for v in samples[:n])
        readings.append(dict(leg=index,armed=armed,command=cmd,n=n,elapsed_ms=ms,off=off,
                             relative_q10=[v-base for v in samples[:n]]))
    passed=passed and 12<row['away']-base<=144 and abs(row['back']-base)<=12 and row['away']-row['back']>8
    return dict(complete=True,passed=passed,motor_command=bool(row['motor']),trip=row['trip'],phase=row['phase'],
                timers=row['timers'],off=row['off'],powerdown=row['down'],sensor_cleanup=row['clean'],
                restored=row['restored'],peak_delta_q10=row['peak']-base,away_delta_q10=row['away']-base if row['away'] else None,
                returned_delta_q10=row['back']-base if row['back'] else None,legs=readings)

def check_wave_inputs():
    """Prove the loopback path against the exact driver. Never use DIG_IN_CTL as an output."""
    src=refs.source('drivers/pinctrl/qcom/pinctrl-spmi-gpio.c').read_text()
    for name,value in {'PMIC_MPP_REG_RT_STS':16,'PMIC_MPP_REG_RT_STS_VAL_MASK':1,
              'PMIC_GPIO_MODE_DIGITAL_INPUT_OUTPUT':2,'PMIC_GPIO_REG_DIG_IN_CTL':0x43}.items():
        m=re.search(r'^#define\s+'+name+r'\s+(0x[0-9a-fA-F]+|[0-9]+)\s*$',src,re.M)
        check(m and int(m[1],0)==value,'loopback register '+name)
    check('pmic_gpio_read(state, pad, PMIC_MPP_REG_RT_STS)' in src and
          'pad->output_enabled && pad->input_enabled' in src and 'pad->lv_mv_type' in src,
          'missing bidirectional pad or input status')
    return True

def wave_result(text):
    rows=set(re.findall(r'p1wave: request=(\d+) samples=(\d+) high=(\d+) rises=(\d+) falls=(\d+) period_ns=(\d+) duty_permille=(\d+) max_gap_ns=(\d+) match=(\d+) motor=(\d+)',text))
    ends=set(re.findall(r'p1wave: ready=(\d+) input=(\d+) slow=(\d+) fast=(\d+) off=(\d+) restored=(\d+) stationary=(\d+) motor=(\d+)',text))
    data=[dict(zip('request samples high rises falls period_ns duty_permille max_gap_ns match motor'.split(),map(int,t))) for t in sorted(rows)]
    end=dict(zip('ready input slow fast off restored stationary motor'.split(),map(int,next(iter(ends))))) if len(ends)==1 else {}
    valid=(end and all(end[k]==1 for k in ('ready','slow','fast','off','restored','stationary')) and not end['motor'] and not end['input'])
    targets={625000:640000,52083:53333}
    ok=len(data)==2 and {x['request'] for x in data}==set(targets) and all(
       9<=x['rises']<=25 and x['rises']-1<=x['falls']<=x['rises'] and 0<x['high']<x['samples']<=8192 and not x['motor'] and
       x['match']==1 and 400<=x['duty_permille']<=600 and abs(x['period_ns']-targets[x['request']])*20<=targets[x['request']] for x in data)
    return dict(measurements=data,cleanup=end,passed=bool(ok and valid))

def field_result(text):
    """Independently reconstruct all table projections, exporting no raw axes."""
    import math,statistics
    trace=sorted(set(tuple(map(int,x)) for x in re.findall(
        r'p1field-private: i=(\d+) ms=(\d+) xyz=(-?\d+),(-?\d+),(-?\d+) q=(\d+) valid=([01]) home=([01])',text)))
    end=set(re.findall(r'p1field: samples=(\d+) valid=(\d+) home=(\d+) span=(\d+) elapsed=(\d+) down=([01]) restored=([01]) idle=([01]) motor=([01])',text))
    if len(end)!=1 or [x[0] for x in trace]!=list(range(128)):return dict(complete=False,count=len(trace))
    r=dict(zip('samples valid home span_q10 elapsed_ms powerdown restored idle motor'.split(),map(int,next(iter(end)))))
    curve=list(struct.iter_unpack('<3h',packet()[8:-4]))
    def dist(u,v):return sum((a-b)**2 for a,b in zip(u,v))
    gap=min(dist(a,b) for i,a in enumerate(curve[:10]) for b in curve[:i])
    def locate(v):
        closest=min(range(10),key=lambda i:dist(v,curve[i]))
        errors=[]
        for i,(a,b) in enumerate(zip(curve[:9],curve[1:10])):
            den=dist(a,b)
            dot=sum((x-y)*(z-y) for x,y,z in zip(v,a,b))
            t=max(0,min(1024,(dot*1024+den//2)//den))
            error=sum(((x-y)*1024-(z-y)*t)**2 for x,y,z in zip(v,a,b))
            errors.append(((error+524288)//1048576,i*1024+t))
        e,q=min(errors)
        valid=e*16<=gap*9 and any(v)
        home=valid and closest<=1 and v[2]<0 and 16*dist(v,curve[-1])<gap
        return q,int(valid),int(home)
    reconstructed=[locate(x[2:5]) for x in trace]
    times=[x[1] for x in trace]
    confirmed=all(x[5:]==z for x,z in zip(trace,reconstructed))
    coords=[x[5] for x in trace if x[6]]
    summary=(len(trace),len(coords),sum(x[7] for x in trace),max(coords)-min(coords) if coords else 0,times[-1])
    clean=(r['powerdown']==r['restored']==r['idle']==1 and r['motor']==0)
    ok=(clean and confirmed and tuple(r.values())[:5]==summary and all(0<b-a<=30 for a,b in zip(times,times[1:])))
    def window(rows):
        centre=[statistics.mean(u) for u in zip(*(x[2:5] for x in rows))]
        return dict(nearest_factory=min(range(10),key=lambda i:dist(centre,curve[i])),
                    home_samples=sum(x[7] for x in rows),valid_samples=sum(x[6] for x in rows),
                    mean_minus_reference_q10=round(statistics.mean(x[5] for x in rows)-locate(curve[-1])[0]),
                    span_q10=max(x[5] for x in rows)-min(x[5] for x in rows),
                    mean_distance_over_gap=round(math.sqrt(dist(centre,curve[-1])/gap),4))
    return dict(**r,complete=ok,independent_projection_match=confirmed,
                max_interval_ms=max(b-a for a,b in zip(times,times[1:])),
                groups=[window(trace[i:i+32]) for i in range(0,len(trace),32)])
