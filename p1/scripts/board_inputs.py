"""Cross-check the offline VM extraction with the phone's signed firmware layout and live DT.
The resulting report contains configuration facts, never calibration values or firmware data.
"""
from pathlib import Path
import json,os,re,struct,xml.etree.ElementTree as ET
from snapshot import ROOT,PRIVATE,check
from board import cells,ranges,parse,P
from ios_images import digest
from store_recovery import write_json
import board_refs as refs,tavil_inputs as tavil

BASE=P/'private/board-config'
INPUT=BASE/'board-inputs'
MANIFEST='d3d12910d316563c19e3e62f89ff703a754230b3d7e78397e3bf756a6a382b5e'

def verified(full=False):
    path=INPUT/'manifest.json'
    check(path.resolve()==path and not INPUT.stat().st_mode&0o077 and digest(path)==MANIFEST,'offline manifest')
    m=json.loads(path.read_bytes())
    saved=json.loads((ROOT/'evidence/p1/vendor-read.json').read_bytes())
    check(saved==json.loads((BASE/'vendor.json').read_bytes()) and saved['verified_luns']==6 and
          saved['protected_unchanged']==7 and saved['recovery_unchanged'] and saved['hfsx_headers_preserved'],
          'board image provenance')
    for name,rec in {'vendor':saved,**saved['firmware']}.items():
        image=BASE/(name+'.img')
        check(rec['block_read_only'] and not rec['device_contents_written'] and
              rec['sha256']==m['inputs'][name] and image.resolve()==image and image.stat().st_size==rec['bytes'] and
              (not full or digest(image)==rec['sha256']),'offline image changed')
    volume,=[x for x in m['erofs'] if x['vendor']]
    check(all(x['checked_all_files'] and 0<=x['start']<x['end']<=saved['bytes'] and
              x['end']-x['start']==4096*x['blocks'] for x in m['erofs']),'incomplete filesystem')
    check({str(x.relative_to(INPUT)) for x in INPUT.rglob('*') if x.is_file()}==set(m['files'])|{'manifest.json'},
          'unlisted board files')
    for key,r in m['files'].items():
        f=INPUT/key
        check(f.resolve()==f and INPUT in f.parents and not f.stat().st_mode&0o077 and
              f.stat().st_size==r['bytes'] and digest(f)==r['sha256'],'member mismatch: '+key)
        if key.startswith('vendor/'):
            check(r['volume_start']==volume['start'] and r['nid']>0,'wrong EROFS volume')
    return m

def check_ngd():
    dt=tree();bus=dt[tavil.BUS]
    check(tavil.strings(bus['reg-names'])==['slimbus_physical','slimbus_bam_physical'] and
          cells(bus['reg'])[:2]==[0x171c0000,0x2c000] and cells(bus['cell-index'])==[1],
          'not the verified audio NGD region')
    source=refs.source('drivers/slimbus/slim-msm-ngd.c').read_text()
    impl=refs.source('drivers/slimbus/slim-msm.c').read_text()
    keys=['NGD_BASE_V1(r) (((r) % 2) ? 0x800 : 0xA00)','NGD_BASE_V2(r) (((r) % 2) ? 0x1000 : 0x2000)',
          'NGD_BASE(r, v) ((v) ? NGD_BASE_V2(r) : NGD_BASE_V1(r))','NGD_CFG = 0x0,','NGD_STATUS = 0x4,',
          'NGD_LADDR = 1 << 1,','dev->ver = readl_relaxed(dev->base);','dev->ver >>= 16;',
          'laddr = readl_relaxed(ngd + NGD_STATUS);','msm_slim_qmi_power_request(dev, false);']
    check(all(k in ' '.join(source.split()) for k in keys),'controller semantics changed')
    check(all(k in impl for k in ('SLIMBUS_PM_INACTIVE_V01 = 1,','SLIMBUS_PM_ACTIVE_V01 = 2,',
          'req.resp_type_valid = 0;', 'SLIMBUS_QMI_POWER_REQ_V01 0x0021')),'unknown power request')
    return True

def tree():
    pre=PRIVATE/'pre-p1';dtb=pre/'live.dtb'
    check(dtb.resolve()==dtb and digest(dtb)==json.loads((pre/'snapshot.json').read_bytes())['files']['live.dtb']['sha256'],
          'live DTB changed')
    return parse(dtb.read_bytes())

def mixer(xml,name):
    found=xml.findall('./path[@name="'+name+'"]')
    check(len(found)==1,'ambiguous audio path '+name)
    out={}
    for elem in found[0]:
        key=elem.attrib['name']
        check(elem.tag=='ctl' and key not in out,'nested or duplicate control')
        out[key]=elem.attrib['value']
    return out

def mic_route(xml,name,tx,adc):
    controls=mixer(xml,name)
    check(controls['AIF1_CAP Mixer SLIM TX'+str(tx)]=='1' and controls['SLIM_0_TX Channels']=='One' and
          controls['CDC_IF TX%d MUX'%tx]=='DEC%d'%tx and controls['ADC MUX%d'%tx]=='AMIC' and
          controls['AMIC MUX%d'%tx]=='ADC%d'%adc and controls['IIR0 INP0 MUX']=='DEC%d'%tx,
          'unexpected microphone chain '+name)
    return dict(path=name,adc=adc,decimator=tx,slim_tx=tx,channels=1)

def audio(dt):
    etc=INPUT/'vendor/etc'
    xml=ET.parse(etc/'mixer_paths_tavil.xml')
    overlay=ET.parse(etc/'mixer_paths_overlay_static.xml')
    platform=ET.parse(etc/'audio_platform_info.xml')
    def src(path):return refs.source(path).read_text(encoding='latin1')
    b=tavil.nodes(dt,src);q=tavil.protocol(src)
    check(b['controller']==1 and b['sound_card']=='sm8150-tavil-snd-card' and
          (q['service'],q['version'],q['instance'],q['select'],q['power'],q['framer'])==(769,1,0,32,33,34),
          'SLIMbus service or device mismatch')
    check('SLIM_QMI_RESP_TOUT (HZ)' in src('drivers/slimbus/slim-msm.h') and
          re.search(r'"cell-index",\s*&dev->ctrl.nr',src('drivers/slimbus/slim-msm-ngd.c')),
          'unknown timeout or controller')
    check(mixer(xml,'audio-record')=={'MultiMedia1 Mixer SLIM_0_TX':'1'},'record path')
    routes=[]
    for label,tx,adc in [('main-mic',5,3),('top-mic',6,1)]:
        ident='SND_DEVICE_IN_'+label.upper().replace('-','_')
        d,=platform.findall('.//device[@name="'+ident+'"][@interface]')
        check(d.get('interface')=='SLIMBUS_0_TX','wrong backend')
        r=mic_route(xml,label,tx,adc)
        key,=[pair[1] for pair in b['analog_routes'] if pair[0]=='AMIC%d'%adc]
        r.update(bias=key,bias_mv=b['microphone_bias_mv'][int(key[-1])-1])
        routes.append(r)
    ov=mixer(overlay,'handset-mic')
    check(ov['SLIM_0_TX Channels']=='Two' and
          all(ov['AMIC MUX%d'%ch]=='ADC%d'%a and ov['ADC MUX%d'%ch]=='AMIC' and
          ov['CDC_IF TX%d MUX'%ch]=='DEC%d'%ch and ov['AIF1_CAP Mixer SLIM TX%d'%ch]=='1'
          for ch,a in ((7,3),(8,1))),'unexpected static handset overlay')
    check(len(xml.findall('./path[@name="handset-mic"]/path[@name="dmic3"]'))==1,'base handset mismatch')
    return dict(card=b['sound_card'],controller=b['controller'],service=q,backend='SLIMBUS_0_TX',
                explicit_routes=routes,static_handset_overlay=['ADC3 to TX7','ADC1 to TX8'],
                base_handset='dmic3',runtime_overlay_selection_verified=False,codec_readback=False,recording_tested=False)

def segments(mdt,read,region):
    check(len(mdt)>=52 and mdt[:7]==b'\x7fELF\x01\x01\x01','MDT ELF')
    offset=struct.unpack_from('<I',mdt,28)[0];step,n=struct.unpack_from('<HH',mdt,42)
    check(step==32 and 2<n<=100 and 52<=offset and offset+n*step<=len(mdt),'MDT bounds')
    check(mdt==read(0)+read(1),'MDT header and metadata differ from split files')
    pieces=[];payload=0
    for i in range(n):
        kind,_,_,address,size,mem,flags,_=struct.unpack_from('<8I',mdt,offset+i*step)
        if size:check(size==len(read(i)),'segment length')
        if i<2:
            check(kind==0,'unexpected loadable header')
            continue
        check(kind==1 and 0<=size<=mem and mem>0 and flags&(1<<27) and (flags>>24)&7!=2 and
              address+mem<=1<<32,'invalid relocatable segment')
        pieces.append((address,address+mem));payload+=size
    pieces.sort();lo=pieces[0][0];start,end=region
    check(all(a[1]<=b[0] for a,b in zip(pieces,pieces[1:])) and
          start%4096==lo%4096==0 and pieces[-1][1]-lo<=end-start,'overlap or region too small')
    return dict(load_segments=len(pieces),file_bytes=payload,relocatable=True,
                memory_span=pieces[-1][1]-lo,reserved_bytes=end-start,requires_relocation=lo!=start)

def sensors(dt):
    folder=INPUT/'modem/image'
    sensor=dt['/soc/qcom,msm-ssc-sensors']
    check(sensor['status'] in (b'ok\0',b'okay\0') and sensor['qcom,firmware-name']==b'slpi_rp\0' and
          'qcom,firmware-name = "slpi_rp"' in refs.source(tavil.SOC+'raphael-sm8150.dtsi').read_text(),'SSC DT')
    region,=ranges(dt['/reserved-memory/pil_slpi_region']['reg'])
    for key,v in dt.items():
        if key.startswith('/reserved-memory/') and key!='/reserved-memory/pil_slpi_region' and 'reg' in v:
            check(all(a>=region[1] or b<=region[0] for a,b in ranges(v['reg'])),'SLPI reservation overlap')
    loads=segments((folder/'slpi_rp.mdt').read_bytes(),lambda i:(folder/('slpi_rp.b%02d'%i)).read_bytes(),region)
    domains=[json.loads((folder/(n+'.jsn')).read_bytes())['sr_domain'] for n in ('slpir','slpius')]
    check([d['subdomain'] for d in domains]==['root_pd','sensor_pd'] and
          all(d['domain']=='slpi' and d['soc']=='msm' for d in domains),'SLPI service domain')
    cfg=INPUT/'vendor/etc/sensors/config'
    platform=json.loads((cfg/'sm8150_ak991x_0.json').read_bytes())
    dev=json.loads((cfg/'ak991x_dri_0.json').read_bytes())
    for x in (platform,dev):
        check('RAPHAEL' in x['config']['hw_platform'] and str(cells(dt['/']['qcom,msm-id'])[0]) in x['config']['soc_id'],
              'wrong magnetometer config')
    mag=platform['ak0991x_0_platform'];c=mag['.config']
    check(mag['owner']==c['owner']==dev['ak0991x_0']['owner']=='sns_ak0991x','sensor family')
    orient=[mag['.orient'][k]['data'] for k in 'xyz']
    check(sorted(v[1:] for v in orient)==list('xyz') and all(v[0] in '+-' for v in orient),'axis mapping')
    return dict(firmware='slpi_rp',layout=loads,magnetometer_driver=mag['owner'],axes=orient,
        platform={k:int(c[k]['data']) for k in ('bus_type','bus_instance','slave_config','min_bus_speed_khz',
          'max_bus_speed_khz','reg_addr_type','dri_irq_num')},
        is_dri=int(dev['ak0991x_0']['.mag']['.config']['is_dri']['data']),
        firmware_launched=False,magnetometer_identified=False,device_calibration_read=False)

def nfc(dt):
    node=dt['/soc/i2c@a84000/nq@28'];config=(INPUT/'vendor/etc/libnfc-nxp.conf').read_text(encoding='latin1')
    check(node['compatible']==b'qcom,nq-nci\0' and cells(node['reg'])==[0x28] and
          re.findall(r'^NXP_NFC_DEV_NODE="([^"]+)"',config,re.M)==['/dev/nq-nci'],'NCI driver')
    names=re.findall(r'^NXP_FW_NAME="([A-Za-z0-9_.]+)"',config,re.M)
    check(len(names)==1,'NFC firmware reference')
    pins={}
    for name in ('irq','ven','firm','clkreq'):
        b=node['qcom,nq-'+name]
        check(b[:4]==dt['/soc/pinctrl@03000000']['phandle'] and len(b)==12 and cells(b)[2]==0,'NCI GPIO group')
        pins[name]=cells(b)[1]
    return dict(driver='qcom,nq-nci',address=cells(node['reg'])[0],pins=pins,config_firmware=names[0],
                chip_id_read=False,hardware_accessed=False)

def gather(full=False):
    m=verified(full);dt=tree()
    doc=dict(manifest_sha256=MANIFEST,member_count=len(m['files']),bytes=sum(v['bytes'] for v in m['files'].values()),
        checked_erofs=len(m['erofs']),audio=audio(dt),sensor=sensors(dt),nfc=nfc(dt),offline=True,
        limits=['Mixer controls and sensor registry entries describe configuration, not observed signals.',
                'The SLPI segment layout was checked offline. No sensor firmware was submitted for execution.',
                'No microphone samples, NFC tag or magnetometer measurements were acquired.'])
    return doc

if __name__=='__main__':
    os.umask(0o077);doc=gather(True)
    write_json(ROOT/'evidence/p1/board-inputs.json',doc)
    print('offline inputs',doc['member_count'],doc['bytes'],doc['audio']['explicit_routes'],doc['sensor']['layout'])
