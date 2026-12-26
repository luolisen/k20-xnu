"""Derive Tavil's two pin states and its sole RPMh request from verified board inputs."""
import json,os
from snapshot import ROOT,check
from store_recovery import write_json
import board_refs as refs,board_inputs as board,tavil_inputs as tv,tavil_supply

def verify():
    tavil_supply.verify()
    d=board.tree()
    blobs={}
    def src(name):
        blobs[name]=refs.FILES[name]
        return refs.source(name).read_text('latin1')
    def clients(ph):
        return [(p,k) for p,v in d.items() for k,b in v.items()
                if k.startswith('pinctrl-') and k[8:].isdigit() and
                any(ph==b[i:i+4] for i in range(0,len(b),4))]
    cfg=tv.nodes(d,src)
    pin=cfg['reset_gpio'];ctl='/soc/pinctrl@03000000'
    node='/soc/msm_cdc_pinctrl@143'
    check(pin==143 and d[tv.CODEC]['qcom,wcd-rst-gpio-node']==d[node]['phandle'] and
          'qcom,lpi-gpios' not in d[node],'wrong reset owner')
    for k,v in d.items():
        if b'gpio143' not in v.get('pins',b'').split(b'\0'):continue
        parent=k.rsplit('/',1)[0]
        if parent.startswith(ctl+'/cdc_reset_ctrl/'):continue
        check(parent.startswith(ctl+'/pri_mi2s_mclk/') and not clients(d[parent]['phandle']),
              'alternate clock pin in use')
    g=d[ctl]['phandle']+pin.to_bytes(4,'big')
    check([(k,attr) for k,v in d.items() for attr,val in v.items() if 'gpio' in attr and g in val]==
          [(node,'qcom,cdc-rst-n-gpio')],'nonexclusive pin')
    pinctrl=src('drivers/pinctrl/qcom/pinctrl-msm.c')
    fields=' '.join(src('drivers/pinctrl/qcom/pinctrl-sm8150.c').split())
    check(all('.'+k+'_bit = '+str(b)+',' in fields for k,b in
             [('mux',2),('pull',0),('drv',6),('oe',9),('in',0),('out',1),('intr_enable',0)]) and
          tv.define(pinctrl,'MSM_NO_PULL')==0 and tv.define(pinctrl,'MSM_PULL_DOWN')==1 and
          'arg = (arg / 2) - 1;' in pinctrl and
          'val |= BIT(g->out_bit);' in pinctrl and 'val &= ~BIT(g->out_bit);' in pinctrl,'TLMM layout changed')
    states=[]
    for i,(name,ma,pull) in enumerate([('active',8,1),('sleep',2,0)]):
        base=ctl+'/cdc_reset_ctrl/cdc_reset_'+name;v=d[base+'/config']
        check(clients(d[base]['phandle'])==[(node,'pinctrl-'+str(i))] and
              board.cells(v['drive-strength'])==[ma] and set(v)=={'drive-strength','pins',
              'bias-pull-down' if pull else 'bias-disable','output-high' if pull else 'output-low'},'pin state '+name)
        states.append(dict(name=name,ma=ma,drive_cfg=(1<<9)|((ma//2-1)<<6)|pull,output=pull<<1))
    codecs='audio-kernel/asoc/codecs/'
    main=src(codecs+'wcd9xxx-core.c').split('ret = msm_cdc_init_supplies(&slim->dev',1)[1]
    seq=['msm_cdc_enable_static_supplies(wcd9xxx->dev','usleep_range(600, 650);','wcd9xxx_reset(&slim->dev);','wcd9xxx_slim_get_laddr(']
    check([main.index(a) for a in seq]==sorted(main.index(a) for a in seq),'supply ordering')
    reset=src(codecs+'wcd9xxx-utils.c').split('int wcd9xxx_reset(struct device *dev)',1)[1].split('EXPORT_SYMBOL(wcd9xxx_reset)',1)[0]
    steps=reset.split('msleep(20);')
    check(len(steps)==3 and 'if (value > 0)' in steps[0] and 'msm_cdc_pinctrl_select_sleep_state(' in steps[0]
          and 'msm_cdc_pinctrl_select_active_state(' in steps[1],'incorrect reset timing')
    v=src(codecs+'msm-cdc-supply.c')
    check('regulator_set_voltage(vsup[i].consumer,' in v and 'regulator_set_load(vsup[i].consumer,' in v
          and 'regulator_enable(supplies[i].consumer)' in v,'board supply path')
    rpm=src('drivers/regulator/rpmh-regulator.c')
    link=d['/soc/rpmh-regulator-bobc1']
    req=cfg['supply_requirements'][-1]
    check(req['load_ua']==16800 and req['voltage_uv']==[3300000,3300000] and
          board.cells(link['qcom,mode-threshold-currents'])==[0,1000000,2000000] and
          board.cells(link['qcom,supported-modes'])==[0,2,4] and 'mv = DIV_ROUND_UP(min_uv, 1000);' in rpm and
          'mode[i].min_load_ua <= load_ua' in rpm and tv.define(rpm,'RPMH_REGULATOR_MODE_PMIC5_BOB_PASS')==2,'VRM selection')
    return dict(reset_gpio=pin,states=states,wait_low_ms=20,wait_high_ms=20,minimum_supply_wait_us=600,
                vrm='bobc1',request_mv=3300,mode=2,verified_blobs=blobs,source=refs.REV,
                limits=['Host evidence only. Reset is isolated from camera use. No direct PMIC or codec writes.'])

if __name__=='__main__':
    os.umask(0o077)
    v=verify();write_json(ROOT/'evidence/p1/tavil-wake.json',v);print(v['states'])

import re
REAR=['cam=5','cam_af=3','cam_session=1']
RETRACTED=sorted(REAR+['cam_hall=3','cam_front_probe=2','cam_front_shot=1','cam_front_motor=0'])
def retracted_profile(args):
    """Eight passive Hall samples, then the retracted front sensor before rear use."""
    return sorted(v for v in args if v.startswith(('cam=','cam_')))==RETRACTED

def sequenced_profile(args):
    """The motor test is closed and its pads restored before the shared probe."""
    return sorted(v for v in args if v.startswith(('cam=','cam_')))==sorted(
        'cam_hall=10' if v=='cam_hall=3' else v for v in RETRACTED)

def camera_profile(args):
    cam=[v for v in args if v.startswith(('cam=','cam_'))]
    check(not cam or sorted(cam)==REAR or retracted_profile(cam) or sequenced_profile(cam),
          'codec sharing requires the session-based rear path')
    return bool(cam)

def share_window(t,shared):
    rows=list(re.finditer(r'^P1share: window=([01]) polls=(\d+)$',t,re.M))
    check(t.count('P1share:')==len(rows)==1 and rows[0].end()<t.find('P1supply: vote') and
          int(rows[0][2])<=600,'invalid codec scheduling report')
    ready=bool(int(rows[0][1]))
    if shared and ready and int(rows[0][2]):
        check('raphael-camera: bobc1 restore request: verified (dirty=0)' in t[:rows[0].start()],
              'no matching camera release')
    return dict(rear_camera_enabled=shared,available=ready,polls=int(rows[0][2]))

RAIL=re.compile(r'^P1rail: stage=([012]) checked=([01]) a=(\d+)/(\d+)/(\d+)/(\d+) b=(\d+)/(\d+)/(\d+)/(\d+)$',re.M)
RESET=re.compile(r'^P1reset: code=([0-9]) pre=(\d+)/(\d+)/(\d+) claimed=([01]) armed=([01]) high=([01]) invoked=([01]) writes=(\d+) restored=([01]) release=([01]) dirty=([0-7])$',re.M)
def decode(t,start,end):
    matches=list(RESET.finditer(t));rails=list(RAIL.finditer(t))
    check(len(matches)==t.count('P1reset:')==1 and len(rails)==t.count('P1rail:')<=3 and
          start<matches[0].start()<end,'missing reset lifetime')
    m=matches[0]
    r=dict(zip('code cfg io irq claimed armed high invoked writes restored release dirty'.split(),map(int,m.groups()),strict=True))
    staged=[]
    for i,v in enumerate(rails):
        k,ok,*fields=map(int,v.groups());a,b=fields[:4],fields[4:]
        check(k==i and start<v.start()<m.start() and (not staged or staged[-1]['checked']) and
              all(0<=x<65536 for x in fields) and max(a[0],b[0],a[3],b[3])<256 and
              (not ok or (a==[150,1800,1800,6] and b[0]==134 and b[1]==b[2] and 3300<=b[1]<=4000 and b[3]==6)),
              'invalid supply sequence')
        staged.append(dict(stage=k,checked=bool(ok),s4=a,bob=b))
    check(max(r.values())<1<<32 and r['invoked']<=r['high']<=r['armed']<=r['claimed'] and
          (not r['claimed'] or (r['cfg'],r['io'],r['irq'])==(1,0,226)) and
          (not rails or r['claimed']) and (not r['armed'] or (staged and staged[0]['checked'])) and
          (not r['high'] or len(staged)==3) and r['restored']<=r['armed'] and
          (not r['release'] or not r['dirty']) and (r['dirty']==0 or r['code'] in (3,8,9)) and
          (0<r['writes']<=10 if r['armed'] else r['writes']==0) and
          (r['code']!=0 or (r['invoked'] and r['restored'] and r['release'] and r['writes']>=7)) and
          (not r['invoked'] or (len(rails)==3 and staged[-1]['checked'] and
          rails[-1].end()<t.find('P1tavil: pin')<t.find('P1tavil: done')<m.start())),'inconsistent reset record')
    r.update(rails=staged,rollback_verified=bool((not r['claimed'] or r['release']) and not r['dirty'] and
             (not r['armed'] or r['restored'])))
    return r
