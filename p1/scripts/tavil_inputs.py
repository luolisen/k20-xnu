"""Bind the recording codec, routes and SLIMbus service to this handset's evidence.
No bus access. Discovery of a DSP service does not show codec presence.
"""
from pathlib import Path
import argparse,json,os,re
from snapshot import ROOT,PRIVATE,check
from ios_images import digest
from board import parse,cells
import board_refs as refs
from store_recovery import write_json
from field_link import reads,continuous

BUS='/soc/slim@171c0000'
CODEC=BUS+'/tavil_codec'
CARD='/soc/qcom,msm-audio-apr/sound-tavil'
SOC='arch/arm64/boot/dts/qcom/'
def strings(b):
    check(b.endswith(b'\0'),'unterminated device-tree string')
    return b[:-1].decode('ascii').split('\0')

def scalar(v,k):
    check(k in v and len(v[k])==4,'wrong cell '+k)
    return cells(v[k])[0]

def define(src,key):
    m=re.findall(r'^#define\s+'+re.escape(key)+r'\s+\(?(0x[0-9a-fA-F]+|[0-9]+)\)?\s*$',src,re.M)
    check(len(m)==1,'unresolved '+key)
    return int(m[0],0)

def nodes(dt,src):
    by={}
    for p,r in dt.items():
        if 'phandle' not in r:continue
        h=r['phandle']
        check(h not in by,'ambiguous phandle')
        by[h]=p
    bus=dt[BUS];codec=dt[CODEC];card=dt[CARD]
    check(all(v.get('status',b'okay\0') in (b'ok\0',b'okay\0') for v in (bus,codec,card)) and
          dt[CARD.replace('tavil','pahu')].get('status')==b'disabled\0','wrong audio path')
    check(strings(card['compatible'])==['qcom,sm8150-asoc-snd-tavil'] and
          strings(codec['compatible'])==['qcom,tavil-slim-pgd'] and
          strings(bus['compatible'])==['qcom,slim-ngd'] and
          strings(card['qcom,model'])==['sm8150-tavil-snd-card'],'codec identity mismatch')
    ctrl=src(SOC+'sm8150.dtsi').split('slim_aud: slim@171c0000 {',1)[1].split('iommu_slim_aud_ctrl_cb:',1)[0]
    def ints(text,k):
        m=re.search(r'^\s*'+re.escape(k)+r'\s*=\s*([^;]+);',text,re.M)
        check(m,'missing source property '+k)
        return [int(x,0) for x in re.findall(r'0x[0-9a-fA-F]+|\d+',m[1])]
    for k in ('cell-index','reg','interrupts','qcom,ea-pc','qcom,apps-ch-pipes'):
        check(cells(bus[k])==ints(ctrl,k),'controller differs '+k)
    check('qcom,iommu-s1-bypass' in bus and 'qcom,iommu-s1-bypass;' in ctrl,'SLIMbus mapping differs')
    overlay=src(SOC+'sm8150-audio-overlay.dtsi').split('wcd934x_cdc: tavil_codec {',1)[1].split('tavil_spi_0:',1)[0]
    for k in ('elemental-addr','qcom,cdc-slim-ifd-elemental-addr'):
        match=re.search(r'^\s*'+re.escape(k)+r'\s*=\s*\[([0-9a-fA-F ]+)\];',overlay,re.M)
        check(match and len(codec[k])==6 and codec[k]==bytes.fromhex(match[1]),'different codec address')
    check(strings(codec['qcom,cdc-slim-ifd'])==['tavil-slim-ifd'],'unexpected interface device')
    for k in ['qcom,cdc-mclk-clk-rate']+['qcom,cdc-micbias%d-mv'%i for i in range(1,5)]:
        check(cells(codec[k])==ints(overlay,k),'different analog property '+k)
    clock=scalar(codec,'qcom,cdc-mclk-clk-rate')
    check(clock==scalar(card,'qcom,tavil-mclk-clk-freq'),'master clocks disagree')
    supplies=[]
    names=strings(codec['qcom,cdc-static-supplies'])
    check(names==re.findall('"([^"]+)"',overlay.split('qcom,cdc-static-supplies =',1)[1].split(';')[0]),'different rails')
    for name in names:
        path=by[codec[name+'-supply']]
        check(path in ('/soc/regulator-pm8150-s4','/soc/rpmh-regulator-bobc1/regulator-pm8150l-bob'),'unknown supply')
        token='pm8150_s4' if path.endswith('-s4') else 'pm8150l_bob'
        check(name+'-supply = <&'+token+'>;' in overlay,'mismatched rail for '+name)
        values={}
        for field in ('voltage','current'):
            key='qcom,'+name+'-'+field
            values[field]=cells(codec[key])
            check(values[field]==ints(overlay,key),'rail '+key)
        supplies.append(dict(name=name,rail=token,voltage_uv=values['voltage'],load_ua=values['current'][0]))
    rst=dt[by[codec['qcom,wcd-rst-gpio-node']]]
    check(strings(rst['compatible'])==['qcom,msm-cdc-pinctrl'] and
          strings(rst['pinctrl-names'])==['aud_active','aud_sleep'],'reset group')
    g=rst['qcom,cdc-rst-n-gpio'];pin=cells(g)[1]
    check(len(g)==12 and by[g[:4]]=='/soc/pinctrl@03000000' and cells(g)[2]==0,'bad reset reference')
    for index,level in enumerate(('high','low')):
        p=by[rst['pinctrl-%d'%index]]
        mux,conf=(dt[p+'/'+n] for n in ('mux','config'))
        check(strings(mux['pins'])==strings(conf['pins'])==['gpio%d'%pin] and mux['function']==b'gpio\0'
              and 'output-'+level in conf and 'output-'+('low' if not index else 'high') not in conf,'contradictory reset')
    lines=strings(card['qcom,audio-routing'])
    routing=src(SOC+'raphael-audio-overlay.dtsi').split('&snd_934x {',1)[1].split('qcom,audio-routing =',1)[1].split(';',1)[0]
    check(lines==re.findall('"([^"]+)"',routing) and len(lines)%2==0,'different board routing')
    links=list(zip(lines[::2],lines[1::2]))
    return dict(sound_card=strings(card['qcom,model'])[0],model='WCD934x / Tavil',transport='SLIMbus NGD',
                controller=scalar(bus,'cell-index'),addresses_match=True,clock_hz=clock,reset_gpio=pin,
                microphone_bias_mv=[scalar(codec,'qcom,cdc-micbias%d-mv'%i) for i in range(1,5)],
                supply_requirements=supplies,analog_routes=[list(p) for p in links if p[0].startswith('AMIC')])

def protocol(src):
    defs=src('drivers/slimbus/slim-msm.h')
    impl=src('drivers/slimbus/slim-msm.c');client=src('drivers/slimbus/slim-msm-ngd.c')
    check('CONFIG_SLIMBUS_MSM_NGD=y' in src('arch/arm64/configs/raphael_user_defconfig') and
          'msm_slim_qmi_init(dev, false)' in client and 'req.instance = (dev->ctrl.nr >> 1);' in impl
          and 'req.mode = SLIMBUS_MODE_MASTER_V01;' in impl and
          'SLIMBUS_QMI_CHECK_FRAMER_STATUS_REQ, 0,' in impl and
          'SLIMBUS_MODE_MASTER_V01 = 2,' in impl,'unverified service semantics')
    afe=src('audio-kernel/include/dsp/apr_audio-v2.h')
    check('MSM_BACKEND_DAI_SLIMBUS_0_TX' in src('audio-kernel/asoc/sm8150.c') and
          define(afe,'SLIMBUS_0_TX')==define(afe,'AFE_PORT_ID_SLIMBUS_MULTI_CHAN_0_TX'),'TX port mapping')
    return dict(service=define(defs,'SLIMBUS_QMI_SVC_ID'),version=define(defs,'SLIMBUS_QMI_SVC_V1'),
         instance=define(defs,'SLIMBUS_QMI_INS_ID'),advertised_master='ADSP',
         select=define(impl,'SLIMBUS_QMI_SELECT_INSTANCE_REQ_V01'),power=define(impl,'SLIMBUS_QMI_POWER_REQ_V01'),
         framer=define(impl,'SLIMBUS_QMI_CHECK_FRAMER_STATUS_REQ'),tx0=define(afe,'SLIMBUS_0_TX'))

def advertisement(t,proto):
    hello=re.findall(r'^adsp: qrtr: HELLO FROM NODE (\d+); ours to it: SENT$',t,re.M)
    rows=re.findall(r'^adsp: qrtr: a service: (\d+) \((0x[0-9a-f]+)\), version (\d+), instance (\d+), at node (\d+) port (\d+)$',t,re.M)
    matches=[(node,port) for svc,h,v,i,node,port in rows if int(svc)==int(h,0)==proto['service']
             and int(v)==proto['version'] and int(i)==proto['instance']]
    check(len(hello)==len(matches)==1 and matches[0][0]==hello[0] and 0<int(matches[0][1])<0xfffffffe,
        'missing, ambiguous or foreign ADSP SLIMbus service')
    return dict(hello=True,announcements=len(rows),matched=True,apr_up='adsp: THE AUDIO DSP IS UP AND LINKED' in t)

def gather(numbers):
    pre=PRIVATE/'pre-p1';dtb=pre/'live.dtb'
    check(dtb.resolve()==dtb and digest(dtb)==json.loads((pre/'snapshot.json').read_bytes())['files']['live.dtb']['sha256'],'unverified DTB')
    hashes={}
    def src(file):
        path=refs.source(file);hashes[file]=refs.FILES[file]
        return path.read_text(encoding='latin1')
    board=nodes(parse(dtb.read_bytes()),src)
    proto=protocol(src)
    trials=[]
    for n in numbers:
        e=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes());run=PRIVATE/'runs'/e['run']
        radio=json.loads((ROOT/f'evidence/p1/field-link-{n}.json').read_bytes())
        t,c=continuous(reads(PRIVATE/'observations'/str(n)/'log',run))
        check(e['run']==radio['run'] and e['kernel_sha256']==radio['kernel_sha256'] and c==radio['coverage'],
              'trial binding mismatch')
        trials.append(dict(trial=n,**advertisement(t,proto),log_sha256=c['analysed_sha256']))
    out=dict(board=board,protocol=proto,source_revision=refs.REV,source_blobs=hashes,service_observations=trials,
             codec_readback=False,recording_tested=False,hardware_writes=False,
             limits=['Board routes describe available inputs. The selected recording mixer path requires vendor configuration.',
                     'QRTR service advertisements do not verify an attached codec or captured samples.'])
    write_json(ROOT/'evidence/p1/tavil-inputs.json',out)
    print(board['sound_card'],'controller',board['controller'],'reset',board['reset_gpio'],'bias',board['microphone_bias_mv'])
    print(proto,'announced in',[t['trial'] for t in trials])
if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('trials',type=int,nargs='*')
    gather(ap.parse_args().trials or [122,123,124])
