#!/usr/bin/env python3
"""Compare the production front driver's S5K3T2 word sequences with this handset's OEM module."""
import hashlib,json,subprocess,re,sys
from board import parse,PRIVATE,P,cells,check
from snapshot import ROOT

def verify():
    src=P/'src/raphael'
    m=P/'private/vendor/camera/com.qti.sensormodule.raphael_sunny_s5k3t2.bin'
    digest=hashlib.sha256(m.read_bytes()).hexdigest()
    check(digest=='14eaf53535c8bac2a1e6ff50c900cc0297af6f90591a6e59508b77e63021e1d0','front module mismatch')
    record=P/'private/camera/sunny.json'
    subprocess.run([sys.executable,src/'tools/camsensor-v1.py',m,'-o',record],check=True,stdout=subprocess.DEVNULL)
    j,=json.loads(record.read_text())
    sensor=j['candidate_sensor']; tables=j['sensor_tables']
    check(j['sha256']==digest and j['container_evidence']=='validated','module parser')
    check([sensor[k] for k in ('name','slave_8bit','chip_id','id_address','id_address_bytes','id_data_bytes')]==
          ['s5k3t2_raphael',0xac,0x3142,0,2,2],'ID and transfer format')
    check([e['kind'] for e in sensor['power']['up']]==['CUSTOM_REG1','VANA','VIO','VDIG','MCLK','RESET'],'supply sequence')
    mode=tables['modes'][1]; stream,=mode['streams']
    check([mode[k] for k in ('line_length','frame_length','lanes','cphy')]==[10880,2064,4,False] and
          [stream[k] for k in ('width','height','data_type','vc','bit_width')]==[2592,1940,43,0,10],'front mode')
    tree=parse((PRIVATE/'pre-p1/live.dtb').read_bytes())
    ph={cells(v['phandle'])[0]:v for v in tree.values() if 'phandle' in v}
    cci=tree['/soc/qcom,cci@ac4a000']; cam=tree['/soc/qcom,cci@ac4a000/qcom,cam-sensor@2']
    gpio=cells(cam['gpios']); chip=gpio[0]
    check(cam['status']==b'ok\0' and cells(cam['cci-master'])==[0] and cells(cam['csiphy-sd-index'])==[1] and
          cells(cam['clock-rates'])==[19200000] and cells(cam['gpio-reset'])==[1] and cells(cam['gpio-vdig'])==[2] and
          gpio==[chip,15,0,chip,12,0,chip,95,0] and cells(cci['gpios'])[:6]==[chip,17,0,chip,18,0],'live camera wiring')
    for name,rail in [('cam_v_custom1','pm8150_l17'),('cam_vana','pm8150l_bob'),('cam_vdig','pm8150l_s8'),('cam_vio','camera_viodd_ldo')]:
        obj=ph[cells(cam[name+'-supply'])[0]]
        check(obj['regulator-name']==rail.encode()+b'\0','rail mismatch '+name)
        if name=='cam_vio':check(cells(obj['gpio'])==[chip,97,0],'VIO enable')
    motor=tree['/soc/ti,drv8846@0']
    for pin,num in [('mode0',21),('mode1',33),('sleep',35),('dir',9),('pwren',130)]:
        check(cells(motor['motor,gpio-'+pin])==[chip,num,0],'motor '+pin)
    handle,chan,period=cells(motor['pwms'])
    check(ph[handle]['compatible']==b'qcom,pwm-lpg\0' and (chan,period)==(1,1000000) and
          ph[handle]==tree['/soc/qcom,spmi@c440000/qcom,pm8150l@5/qcom,pwms@bc00'],'PWM route')
    source=(src/'kernel/bsd/dev/hakios.raphael-front-table.h').read_text()
    settings=dict(tables['settings']);settings['init'],=settings['init'];settings['mode']=mode['registers']
    lengths={}
    for name,sequence in settings.items():
        part=source.split('raphael_front_'+name+'[] = {')[1].split('};')[0]
        entries=[]
        for line in part.strip().splitlines():
            row=re.fullmatch(r'\s*\{(0x[0-9a-f]+), (0x[0-9a-f]+), ([0-9]+)\},',line)
            check(row is not None,'unrecognized table row')
            entries.append(tuple(int(v,0) for v in row.groups()))
        expected=[]
        for x in sequence:
            check([x[k] for k in ('address_bytes','data_bytes','operation_raw','slave_override')]==[2,2,0,None],'unexpected operation')
            word,=x['values'];expected.append((x['address'],word,x['delay_us']))
        check(entries==expected and len(expected)>0,'word or delay mismatch '+name)
        lengths[name]=len(entries)
    check(len(lengths)==6 and sum(lengths.values())==347,'sequence coverage')
    result=dict(module_sha256=digest,word_counts=lengths,live_dt_cci_mclk_reset_vdig_vio_rails=True,
        mode_1=[2592,1940,10,4],drv8846_dt_pins_pwm=True,motor_exercised=False,
        scope='OEM word comparison and live DT only. No assertion of sensor or lift operation.')
    (ROOT/'evidence/p1/front-inputs.json').write_text(json.dumps(result,indent=2)+'\n')
    print('S5K3T2',lengths,'DT matches; motor not actuated')
if __name__=='__main__':verify()
