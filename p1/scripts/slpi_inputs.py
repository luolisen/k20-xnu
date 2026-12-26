"""Raphael sensor DSP inputs. Never mount persist, export calibration or change the backups."""
import argparse,hashlib,json,os,re,struct,subprocess,zlib
from pathlib import Path
import board_inputs as board,board_refs as refs
from board import cells,ranges,parse,M
from snapshot import check,PRIVATE,ROOT
from pack_ram import P,S
from ios_images import digest
from store_recovery import write_json

SSC='/soc/qcom,ssc@5c00000'
SMP='/soc/qcom,smp2p-dsps@1799000c'
EDGE='/soc/qcom,glink/dsps'
REGION='/reserved-memory/pil_slpi_region'
FW=board.INPUT/'modem/image'
FILE='slpi-raphael.fw'
HEADER=ROOT/'p1/src/p1-slpi-layout.h'
DTS='arch/arm64/boot/dts/qcom/'
VAYU='e7065ca6017e9cb1a643c8d95393a8e033f8afad'
VPATH='ports/vayu/ios16-xnu8796/bsd/dev/'
REF=Path('/Volumes/ExStorage/k20-xnu-p0.xV9Fs1kY/nomorecoolnicknames--hackios-xnu-kernel-vayu-common.git')
def resource(n,k):
    values=cells(n[k])
    check(len(values)==1,'expected one DT cell '+k)
    return values[0]
def layout(dt):
    s=dt[SSC];pair=dt[SMP];link=dt[EDGE]
    def ref(node,k,path):check(resource(node,k)==resource(dt[path],'phandle'),'unexpected DT target '+k)
    check(dt['/']['model']==b'RAPHAEL\0' and cells(dt['/']['qcom,msm-id'])==[339,0x20000] and
          s['compatible']==b'qcom,pil-tz-generic\0' and s['status'] in (b'ok\0',b'okay\0') and
          s['qcom,firmware-name']==b'slpi\0' and dt['/soc/qcom,msm-ssc-sensors']['qcom,firmware-name']==b'slpi_rp\0'
          and resource(s,'qcom,pas-id')==12 and resource(s,'qcom,smem-id')==424 and
          'qcom,signal-aop' in s and 'qcom,keep-proxy-regs-on' in s,'unexpected PIL configuration')
    ref(s,'memory-region',REGION)
    check(s['qcom,proxy-reg-names']==b'vdd_cx\0vdd_mx\0' and resource(s,'qcom,proxy-timeout-ms')==10000 and
          resource(s,'qcom,sysmon-id')==3 and resource(s,'qcom,ssctl-instance-id')==0x16,'different SLPI platform')
    arc=refs.source('drivers/regulator/rpmh-regulator.c').read_text()
    lev=refs.source('include/dt-bindings/regulator/qcom,rpmh-regulator.h').read_text()
    clk=refs.source('drivers/clk/qcom/clk-rpmh.c').read_text()
    check(re.search(r'#define\s+RPMH_REGULATOR_LEVEL_OFFSET\s+1\b',lev) and
          re.search(r'#define\s+RPMH_REGULATOR_LEVEL_TURBO\s+\(384 \+ RPMH_REGULATOR_LEVEL_OFFSET\)',lev) and
          'aggr_vreg->level[i] += RPMH_REGULATOR_LEVEL_OFFSET;' in arc and
          'DEFINE_CLK_RPMH_ARC(sm8150, bi_tcxo, bi_tcxo_ao, "xo.lvl", 0x3, 0x0,' in clk,
          'unverified proxy or crystal vote')
    lk=dt['/soc/hwlock@1f40000']; sys=dt['/soc/syscon@1f40000']
    check(cells(lk['syscon'])==[resource(sys,'phandle'),0,0x1000] and cells(sys['reg'])==[0x1f40000,0x20000] and
          cells(dt['/soc/qcom,smem@8600000']['hwlocks'])==[resource(lk,'phandle'),3] and
          cells(dt['/soc/qcom,qmp-aop@c300000']['reg'])==[0xc300000,4096,0x17c0000c,4],
          'different shared memory lock or AOP doorbell')
    (lo,hi),=ranges(dt[REGION]['reg'])
    check((lo,hi-lo)==(0x97b00000,0x1400000) and 'no-map' in dt[REGION] and
          ranges(dt['/reserved-memory/smem']['reg'])==[(0x86000000,0x86200000)],'unknown SLPI or SMEM region')
    uefi=(M/'Platforms/Xiaomi/raphaelPkg/Library/MemoryMapLib/MemoryMapLib.c').read_text()
    region,=re.findall(r'\{"PIL Reserved",\s*(0x\w+),\s*(0x\w+),\s*AddMem,\s*MEM_RES,\s*WRITE_COMBINEABLE,\s*Reserv,\s*UNCACHED_UNBUFFERED_XN\}',uefi)
    start,span=[int(k,16) for k in region]
    check(start<=lo<hi<=start+span,'SLPI outside UEFI reservation')
    for suffix,reg,rail in (('cx','l8','lcx.lvl'),('mx','l4','lmx.lvl')):
        parent='/soc/rpmh-regulator-'+rail.replace('.','')
        ref(s,'vdd_'+suffix+'-supply',parent+'/regulator-pm8150-'+reg+'-level')
        check(dt[parent]['qcom,resource-name']==rail.encode()+b'\0' and
              cells(s['qcom,vdd_'+suffix+'-uV-uA'])==[385,0],'unexpected shared rails')
    check(s['clock-names']==s['qcom,proxy-clock-names']==b'xo\0' and
          cells(s['clocks'])==[resource(dt['/soc/qcom,rpmhclk'],'phandle'),0] and
          cells(s['mboxes'])==[resource(dt['/soc/qcom,qmp-aop@c300000'],'phandle'),0] and
          s['mbox-names']==b'slpi-pil\0','unexpected XO or AOP source')
    syscon=dt['/soc/syscon@17c0000c'];apcs=dt['/soc/mailbox@17c00000']
    check(cells(syscon['reg'])==[0x17c0000c,4] and cells(apcs['reg'])==[0x17c00000,4096] and
          cells(pair['qcom,ipc'])==[resource(syscon,'phandle'),0,26] and
          cells(link['mboxes'])==[resource(apcs,'phandle'),24] and
          cells(pair['qcom,smem'])==[481,430] and resource(pair,'qcom,local-pid')==0 and
          resource(pair,'qcom,remote-pid')==resource(link,'qcom,remote-pid')==3 and
          link['transport']==b'smem\0' and link['label']==b'slpi\0','unexpected SMEM edge')
    state=resource(dt[SMP+'/slave-kernel'],'phandle')
    check(cells(s['interrupts-extended'])[4:]==[n for bit in (0,2,1,3) for n in (state,bit,0)] and
          s['interrupt-names']==b'qcom,wdog\0qcom,err-fatal\0qcom,proxy-unvote\0qcom,err-ready\0qcom,stop-ack\0' and
          cells(s['qcom,smem-states'])==[resource(dt[SMP+'/master-kernel'],'phandle'),0] and
          s['qcom,smem-state-names']==b'qcom,force-stop\0','unexpected ready or stop bits')
    q=dt[EDGE+'/qcom,slpi_qrtr'];rpc=dt[EDGE+'/qcom,msm_fastrpc_rpmsg']
    check(q['qcom,glink-channels']==b'IPCRTR\0' and cells(q['qcom,intents'])==[2048,5,8192,3,17408,2]
        and rpc['qcom,glink-channels']==b'fastrpcglink-apps-dsp\0' and cells(rpc['qcom,intents'])==[100,64],
        'unexpected sensor channels')
    smmu=resource(dt['/soc/apps-smmu@0x15000000'],'phandle')
    ctx=sorted(cells(n['iommus']) for p,n in dt.items() if p.startswith('/soc/qcom,msm_fastrpc/')
            and n.get('label')==b'sdsprpc-smd\0')
    check(ctx==[[smmu,i,0] for i in (0x5a1,0x5a2,0x5a3)],'different sensor DSP stream IDs')
    source=refs.source(DTS+'sm8150.dtsi').read_text()
    block=source.split('pil_ssc: qcom,ssc@5c00000 {',1)[1].split('};',1)[0]
    check(all(k in block for k in ('qcom,pas-id = <12>','qcom,smem-id = <424>','qcom,signal-aop;',
          'memory-region = <&pil_slpi_mem>','qcom,keep-proxy-regs-on;')) and
          'reg = <0x0 0x97b00000 0x0 0x1400000>;' in source and 'mboxes = <&apcs_glb 24>;' in source,'MiCode reference changed')
    return dict(reserved_bytes=hi-lo,base=lo,pas=12,host=3,crash_item=424,remote_item=481,local_item=430,
                smp2p_bit=26,glink_bit=24,connection='IPCRTR',rails=['lcx.lvl','lmx.lvl'],
                rpc_stream_ids=[v[1] for v in ctx],uefi_reserved=True)
def registry():
    base=PRIVATE/'pre-p1';image=base/'persist.img'
    before=json.loads((base/'snapshot.json').read_bytes())['files'][image.name]['sha256']
    check(image.resolve()==image and digest(image)==before,'persist backup changed')
    def read(rel):
        return subprocess.check_output(['7z','x','-so',image,'sensors/'+rel])
    def value(name):
        blob=json.loads(read('registry/registry/'+name))
        check(list(blob)==[name],'unexpected sensor registry group')
        return blob[name]
    sensors=set(read('sensors_list.txt').decode('ascii').split())
    check({'mag','accel','gyro'}<=sensors,'missing original sensor types')
    verified=[];axes={}
    for prefix,name,fields in [('ak0991x_0_platform','sm8150_ak991x_0.json',['config','orient']),
                    ('icm4x6xx_0_platform','sm8150_icm4x6xx_0.json',['config','orient']),
                    ('ak0991x_0','ak991x_dri_0.json',['mag.config']),
                    ('icm4x6xx_0','icm4x6xx_0.json',['accel.config','gyro.config'])]:
        config=json.loads((board.INPUT/'vendor/etc/sensors/config'/name).read_bytes())
        for k in fields:
            row=prefix+'.'+k
            orig=config[prefix]
            for part in k.split('.'):orig=orig['.'+part]
            check(value(row)==orig,'vendor and persist disagree in '+row)
            verified.append(row)
            if k=='orient':
                xyz=[orig[a]['data'] for a in 'xyz']
                check(all(re.fullmatch('[+-][xyz]',a) for a in xyz) and
                      sorted(a[1] for a in xyz)==list('xyz'),'not a signed permutation')
                axes[prefix]=xyz
    check(digest(image)==before,'persist changed during read')
    return dict(compared=verified,axes=axes,sensor_types_confirmed=['mag','gyro','accel'],
        source='offline ext4 snapshot, no journal replay',calibration_exported=False,source_unchanged=True)
def firmware(dt):
    m=(FW/'slpi_rp.mdt').read_bytes()
    region,=ranges(dt[REGION]['reg'])
    def raw(i):return (FW/('slpi_rp.b%02d'%i)).read_bytes()
    stats=board.segments(m,raw,region)
    count=struct.unpack_from('<H',m,44)[0]
    check(count==22 and len(m)==8380 and len(raw(0))==52+count*32 and len(raw(1))==7624,'wrong firmware split')
    entries=[struct.unpack_from('<8I',m,52+i*32) for i in range(count)]
    check(entries[1][6]>>24&7==2 and entries[1][4]==len(raw(1)),'invalid MDT metadata')
    start=min(row[3] for row in entries[2:])
    data=bytearray(m)
    for i,row in enumerate(entries[2:],2):
        delta=row[3]-start
        check(delta%4==0 and delta+row[5]<=region[1]-region[0] and row[3]>=start,'PIL relocation overflow')
        if row[4]:data.extend(raw(i))
    check(stats['load_segments']==20 and stats['memory_span']==region[1]-region[0] and
          len(data)==len(m)+stats['file_bytes'] and start==0x97300000,'sensor image layout')
    return bytes(data),dict(**stats,mdt_bytes=len(m),link_base=start,packed_bytes=len(data),
          packed_sha256=hashlib.sha256(data).hexdigest(),crc32=zlib.crc32(data),header_crc32=zlib.crc32(m))
def header(boardinfo,fw):
    fields={'BASE':boardinfo['base'],'LENGTH':boardinfo['reserved_bytes'],'LINK':fw['link_base'],
            'MDT':fw['mdt_bytes'],'BYTES':fw['packed_bytes'],'CRC':fw['crc32'],'HEADER_CRC':fw['header_crc32'],
            'COUNT':fw['load_segments'],'PAS':boardinfo['pas'],'HOST':boardinfo['host'],'CRASH':boardinfo['crash_item'],
            'IN':boardinfo['remote_item'],'OUT':boardinfo['local_item'],'SMP_BIT':boardinfo['smp2p_bit'],'GLINK_BIT':boardinfo['glink_bit']}
    return ('/* Generated from the Raphael live DT and the verified slpi_rp files. */\n'
            '#ifndef P1_SLPI_LAYOUT_H\n#define P1_SLPI_LAYOUT_H\n'+
            ''.join('#define P1_SLPI_%s 0x%xu\n'%(k,v) for k,v in fields.items())+'#endif\n').encode()
def verify(generate=False,full=False):
    board.verified(full)
    dt=board.tree();facts=layout(dt)
    packed,spec=firmware(dt)
    path=P/'out/board/raphael.dtb'
    check(digest(path)==json.loads((ROOT/'evidence/p1/board.json').read_bytes())['sha256'] and
          layout(parse(path.read_bytes()))==facts,'different assembled DT')
    ref_ssc=subprocess.check_output(['git','--git-dir='+str(REF),'show',VAYU+':'+VPATH+'vayu_ssc.c'])
    wire=hashlib.sha256(ref_ssc).hexdigest()
    check(wire=='0a2c6900f9c2cc08bcfcfd11fda88ade8bbe252ef26e7d94742bb403c9891ac5' and
          all(w in ref_ssc for w in (b'SSC_MSG_SUID_REQUEST',b'SSC_MSG_CONTROL',b'SSC_MSG_REPORT_LARGE',
          b'SSC_MSG_SENSOR_SAMPLE',b'0xababababababababULL',b'pb_fixed32(&req, 2, msg_id)')),'unexpected SSC protocol reference')
    cfg=board.sensors(dt)
    reg=registry()
    check(reg['axes']['ak0991x_0_platform']==cfg['axes'],'different magnetometer axes')
    generated=header(facts,spec)
    if generate:HEADER.write_bytes(generated)
    check(HEADER.resolve()==HEADER and HEADER.read_bytes()==generated,'stale SLPI header')
    return packed,dict(build='raphael',hardware=facts,firmware=spec,registry=reg,micode=refs.REV,
        source_manifest=board.MANIFEST,compared_port={'vayu':VAYU,'ssc_sha256':wire},sensor_sampling_verified=False,
        firmware_launched=False,device_access=False,full_offline_image_hashes=full)
def validate(tree,packed,paired=False):
    import passive_loc
    dst=tree/'fw'/FILE
    light=os.path.lexists(tree/'bin/p1-light')
    if light:
        import light_inputs
        check(paired,'unpaired ambient-light profile')
        light_inputs.validate(tree)
    check(paired==os.path.lexists(tree/'fw/adsp.mdt')==os.path.lexists(tree/'bin/av-playback'),
          'firmware and media test must match the sensor mode')
    check(tree.name=='root-device' and tree.resolve()==tree and dst.resolve()==dst and
          dst.is_file() and dst.read_bytes()==packed and not dst.stat().st_mode&0o022 and
          (tree/'etc/rc.jobs').read_bytes()==(passive_loc.light_jobs(tree) if light else (ROOT/'p1/src'/('rc-dual-dsp' if paired else 'rc-compass' if (tree/'lib/libp1.compass.dylib').is_file() else 'rc-motion' if (tree/'bin/p1-motion').is_file() else 'rc-device')).read_bytes()) and
          not any(os.path.lexists(tree/'fw'/k) for k in ('raphael-oem-lift','raphael-hall.bin',
          'raphael-camera-front-ready','raphael-press.bin','network','sensors.pak')),'different SLPI image inputs')
def stage(tree,packed):
    from store_root import U
    check(tree==U/'root-device' and tree.resolve()==tree and (tree/'fw').resolve()==tree/'fw','temporary device root required')
    dst=tree/'fw'/FILE
    with dst.open('xb') as f:f.write(packed)
    dst.chmod(0o644)
    validate(tree,packed)
def profile(args,level=1):
    check(level in (1,2,3,4,5,6,7,8,9,10),'invalid sensor mode')
    fields=set(args);names=[s.split('=',1)[0] for s in args]
    audio={'adsp=1','sound=4','sound_below=240','sound_gain=0'} if level>=9 else {'adsp=0'}
    check({v for v in args if v.startswith(('adsp','sound'))}==audio,'different sound profile')
    check(len(names)==len(set(names)) and {f'p1_slpi={level}','ufs_write=0','modem=0','wifi=1','ipa_preboot=2',
          'ufs=2','p1_rmtfs=1','power_policy=1','cpufreq=3','cpus=7','wifi_file=0','chg=0'}<=fields and
          not any(n.startswith(('cam','p1_av','p1_bus','p1_md','var_hfs','p1_join','p1_nfc','rec_','p1_slim',
              'touch_lat','touch_exit','btr','adsp_step','p1_cut','mic','ufs_native','p1_rf','loader_return',
              'p1_gsi','p1_wan')) for n in names),'invalid sensor RAM probe arguments')
if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--generate',action='store_true')
    ap.add_argument('--full',action='store_true')
    ap.add_argument('--stage',type=Path)
    a=ap.parse_args()
    blob,doc=verify(a.generate,a.full)
    if a.stage:stage(a.stage.absolute(),blob)
    if a.full:write_json(ROOT/'evidence/p1/slpi-inputs.json',doc)
    print('SLPI',len(blob),'bytes,',doc['firmware']['load_segments'],'load segments,',
          len(doc['registry']['compared']),'registry groups agree with vendor')
