"""Derive handset TX7/TX8 from the pinned Raphael mixer, driver and APR layouts."""
import argparse,hashlib,json,os,re
from snapshot import ROOT,check
from store_recovery import write_json
import board_refs as refs,tavil_capture as cap,tavil_inputs as tv

HEADER=ROOT/'p1/src/p1-tavil-tx.h'
REPORT=ROOT/'evidence/p1/tavil-tx-inputs.json'

def generate():
    rec=cap.verify()
    history=json.loads((ROOT/'evidence/p1/slim-171.json').read_bytes())
    check(history['level']==8 and history['trial']==171 and history['run']=='20261220T143904Z' and
          history['board_manifest']==rec['manifest'] and history['clock_sequence_verified'] and
          history['codec_identity_verified'] and history['orderly_shutdown'] and
          history['wcd']['state']==dict(reset_id=0x01080001,clock_id=0x01080001,clock=1,release=1,dirty=0,down=1),
          'missing codec reference')
    hashes={}
    def src(path):
        f=refs.source(path);hashes[path]=refs.FILES[path]
        return f.read_text('latin1')
    q=src(cap.CODEC+'wcd934x/wcd934x.c')
    h=src('audio-kernel/include/asoc/wcd934x_registers.h')
    tbl=src(cap.CODEC+'wcd934x/wcd934x-tables.c')
    access=set(re.findall(r'\[WCD934X_REG\((WCD934X_\w+)\)\]\s*=\s*WCD934X_READ_WRITE,',tbl))
    def reg(name):
        name='WCD934X_'+name
        check(name in access,'invalid codec target '+name)
        return tv.define(h,name)
    def tokens(s,*items):
        s=' '.join(s.split())
        for k in items:check(k in s,'missing reference '+k)
    codes=rec['route'];ports=codes['ports']
    check(ports==[7,8] and codes['adc']==[3,1] and codes['gain']==[5,5] and codes['bias_mv']==[2700,2700],
          'unexpected microphone routing')
    tokens(q,'WCD9XXX_CH(7, 7), WCD9XXX_CH(8, 8),',
        'adc_mux_text[] = { "DMIC", "AMIC", "ANC_FB_TUNE1", "ANC_FB_TUNE2"',
        'amic_mux_text[] = { "ZERO", "ADC1", "ADC2", "ADC3", "ADC4"',
        'return (micb_mv - 1000) / 50;','snd_soc_update_bits(codec, micb_reg, 0xC0, 0x40);',
        'snd_soc_update_bits(codec, micb_reg, 0xC0, 0x00);','/* wait for cnp time */ usleep_range(1000, 1100);',
        'if (amic_reg == WCD934X_ANA_AMIC1 || amic_reg == WCD934X_ANA_AMIC3) mask = 0x40;',
        'snd_soc_update_bits(codec, tx_vol_ctl_reg, 0x10, 0x10);','{48000, 0x4}',
        'snd_soc_update_bits(codec, hpf_gate_reg, 0x02, 0x02);','usleep_range(1000, 1010);',
        'snd_soc_update_bits(codec, hpf_gate_reg, 0x02, 0x00);','msecs_to_jiffies(300)',
        'snd_soc_write(codec, tx_gain_ctl_reg, snd_soc_read(codec, tx_gain_ctl_reg));')
    for key,v in [('TX_UNMUTE_DELAY_MS',40),('AMIC_PWR_LVL_MASK',96),('AMIC_PWR_LVL_SHIFT',5),
            ('AMIC_PWR_LEVEL_LP',0),('AMIC_PWR_LEVEL_HP',2),('DEC_PWR_LVL_LP',2),
            ('DEC_PWR_LVL_HP',4),('DEC_PWR_LVL_DF',0),('DEC_PWR_LVL_MASK',6)]:
        check(tv.define(q,'WCD934X_'+key)==v,'invalid power or settle configuration')
    rows=dict(mux=[],voltage=[],bias_on=[],adc_on=[],mute=[],fs=[],enable=[],unmute=[],release_hold=[],
              disable=[],power_idle=[],adc_off=[],bias_off=[])
    paths=[]
    for i,(tx,adc) in enumerate(zip(ports,codes['adc'])):
        cfg='CDC_IF_ROUTER_TX_MUX_CFG'+str(i+1);shift=(6,0)[i]
        sel='CDC_TX_INP_MUX_ADC_MUX%d_CFG1'%(3,0)[i];bit=(2,4)[i]
        mux='CDC_TX_INP_MUX_ADC_MUX%d_CFG0'%tx
        tokens(q,f'WCD_DAPM_ENUM(cdc_if_tx{tx}, WCD934X_{cfg}, {shift},',
            f'cdc_if_tx{tx}_mux_text[] = {{ "ZERO", "RX_MIX_TX{tx}", "DEC{tx}",',
            f'WCD_DAPM_ENUM_EXT(tx_adc_mux{tx}, WCD934X_{sel}, {bit},',f'WCD_DAPM_ENUM(tx_amic_mux{tx}, WCD934X_{mux}, 0,',
            f'SND_SOC_DAPM_MUX_E("ADC MUX{tx}", WCD934X_CDC_TX{tx}_TX_PATH_CTL, 5, 0,',
            f'SOC_SINGLE_TLV("ADC{adc} Volume", WCD934X_ANA_AMIC{adc}, 0, 20, 0, analog_gain)',
            f'SND_SOC_DAPM_ADC_E("ADC{adc}", NULL, WCD934X_ANA_AMIC{adc}, 7, 0,')
        a=reg('ANA_AMIC%d'%adc);hold=reg('ANA_AMIC%d'%(adc+1));bias=reg('ANA_MICB%d'%adc)
        ctl,conf,gain,gate=[reg('CDC_TX%d_TX_'%tx+post) for post in ('PATH_CTL','PATH_CFG0','VOL_CTL','PATH_SEC2')]
        paths.append([a,conf,gain,gate])
        rows['mux'].extend([(reg(cfg),3<<shift,2<<shift),(reg(sel),3<<bit,1<<bit),(conf,128,0),
                            (reg(mux),7,adc),(a,31,codes['gain'][i])])
        rows['voltage'].append((bias,63,(codes['bias_mv'][i]-1000)//50))
        rows['bias_on'].append((bias,192,64));rows['adc_on'].extend([(a,128,128),(hold,64,64)])
        rows['mute'].append((ctl,16,16));rows['fs'].append((ctl,15,4));rows['enable'].append((ctl,32,32))
        rows['unmute'].append((ctl,16,0));rows['release_hold'].append((hold,64,0))
        rows['disable'].append((ctl,32,0));rows['power_idle'].append((conf,6,0))
        rows['adc_off'].append((a,128,0));rows['bias_off'].append((bias,192,0))
    slave=src(cap.CODEC+'wcd9xxx-slimslave.c')
    slh=src(cap.CODEC+'wcd9xxx-slimslave.h')
    tokens(src(cap.CODEC+'wcd9xxx-rst.c').split('static int wcd934x_bring_up',1)[1].split('static int wcd9360',1)[0],
           'wcd_type->slim_slave_type = WCD9XXX_SLIM_SLAVE_ADDR_TYPE_1;')
    tokens(slave,'sh_ch.port_tx_cfg_reg_base = 0x050;','SB_PGD_PORT_TX_OR_UR_CFG(codec_port), 0x02);',
        'payload |= 1 << tx->shift;','prop.ratem = (rate/4000);','prop.sampleszbits = bit_width;',
        'SB_PGD_TX_PORT_MULTI_CHANNEL_0(codec_port), payload & 0x00FF);',
        'SB_PGD_TX_PORT_MULTI_CHANNEL_1(codec_port), (payload & 0xFF00)>>8);',
        'sh_ch.port_tx_cfg_reg_base, codec_port), WATER_MARK_VAL);','slim_connect_src(wcd9xxx->slim, tx->sph, tx->ch_h);')
    tokens(slh,'(SB_PGD_PORT_BASE + 0x100 + 4*port_num)','(SB_PGD_PORT_BASE + 0x101 + 4*port_num)',
           '(0x1F0 + port)','SLAVE_PORT_WATER_MARK_12BYTES << SLAVE_PORT_WATER_MARK_SHIFT')
    wm=(tv.define(slh,'SLAVE_PORT_WATER_MARK_12BYTES')<<tv.define(slh,'SLAVE_PORT_WATER_MARK_SHIFT'))|tv.define(slh,'SLAVE_PORT_ENABLE')
    check(wm==5 and tv.define(slh,'SB_PGD_PORT_BASE')==0 and tv.define(h,'WCD934X_SLIM_PGD_PORT_INT_TX_EN0')==0x32,
          'invalid TX interface fields')
    for k,v in [('STATUS_TX_0',0x36),('STATUS_TX_1',0x37),('TX_SOURCE0',0x70)]:
        check(tv.define(h,'WCD934X_SLIM_PGD_PORT_INT_'+k)==v,'different port IRQ mapping')
    ifd=[[0x1f0+p,0x100+4*p,0x101+4*p,0x50+p] for p in ports]
    defs=src('drivers/slimbus/slim-msm.h');ngd=src('drivers/slimbus/slim-msm-ngd.c')
    bus=src('drivers/slimbus/slimbus.c');api=src('include/linux/slimbus/slimbus.h')
    for key,v in [('CONNECT_SRC',0x2c),('GENERIC_ACK',0x25),('DEF_ACT_CHAN',0x21),('CHAN_CTRL',0x23),('RECONFIG_NOW',0x24)]:
        check(tv.define(defs,'SLIM_USR_MC_'+key)==v,'different opcode')
    check(tv.define(defs,'MSM_SAT_SUCCSS')==32 and tv.define(ngd,'SLIM_ROOT_FREQ')//tv.define(api,'SLIM_CL_PER_SUPERFRAME')==4000,
          'different framer')
    tokens(ngd,'txn->ec = -EIO;','if (!(buf[4] & MSM_SAT_SUCCSS))','wbuf[i++] = txn->la;',
           'wbuf[txn.len] = slc->prop.sampleszbits >> 2;','if (slc->coeff == SLIM_COEFF_3) wbuf[txn.len] |= 1 << 5;',
           'wbuf[txn.len++] = slc->rootexp << 4 | slc->prop.prot;','wbuf[txn.len++] = slc->prrate;',
           'wbuf[txn.len++] = (u8) (SLIM_CH_REMOVE << 6) |','wbuf[1] = sb->laddr;')
    tokens(api,'SLIM_CH_ACTIVATE, SLIM_CH_SUSPEND, SLIM_CH_REMOVE,','enum slim_ch_proto { SLIM_HARD_ISO, SLIM_AUTO_ISO,')
    tokens(bus,'prop->prot = SLIM_HARD_ISO;','slc->rootexp = exp;','pr |= 0x80;','slc->prrate = slim_calc_prrate(ctrl, prop);')
    # 48000/4000 = 3*2^2. Exact hard isochronous, four slots, 4k family.
    channel=[(16>>2)|(1<<5),2<<4,128|(2+1)]
    apr=src('audio-kernel/include/dsp/apr_audio-v2.h')
    constants={'AFE_PORT_ID_SLIMBUS_MULTI_CHAN_0_TX':0x4001,'AFE_PARAM_ID_SLIMBUS_CONFIG':0x10212,
        'AFE_API_VERSION_SLIMBUS_CONFIG':1,'AFE_SLIMBUS_DEVICE_1':0,'AFE_PORT_MAX_AUDIO_CHAN_CNT':8,
        'AFE_PORT_CMD_DEVICE_START':0x100e5,'AFE_PORT_CMD_DEVICE_STOP':0x100e6,'AFE_PORT_CMD_SET_PARAM_V2':0x100ef,
        'AFE_MODULE_AUDIO_DEV_INTERFACE':0x1020c,'ASM_DATA_EVENT_READ_DONE_V2':0x10d9a,'ASM_DATA_CMD_READ_V2':0x10dac,
        'ASM_STREAM_CMD_OPEN_READ_V3':0x10db4,'ASM_MEDIA_FMT_MULTI_CHANNEL_PCM_V2':0x10da5,'ASM_SESSION_CMD_RUN_V2':0x10daa,
        'ASM_CMD_SHARED_MEM_MAP_REGIONS':0x10d92,'ASM_CMDRSP_SHARED_MEM_MAP_REGIONS':0x10d93,
        'ASM_CMD_SHARED_MEM_UNMAP_REGIONS':0x10d94,'ASM_STREAM_CMD_CLOSE':0x10bcd,'ASM_STREAM_CMD_SET_ENCDEC_PARAM':0x10c10,
        'ASM_PARAM_ID_ENCDEC_ENC_CFG_BLK_V2':0x10da3,'ADM_CMD_MATRIX_MAP_ROUTINGS_V5':0x10325,'ADM_CMD_DEVICE_OPEN_V5':0x10326,
        'ADM_CMDRSP_DEVICE_OPEN_V5':0x10329,'ADM_CMD_DEVICE_CLOSE_V5':0x10327,'ADM_MATRIX_ID_AUDIO_TX':1,
        'PCM_CHANNEL_FL':1,'PCM_CHANNEL_FR':2,'ADSP_MEMORY_MAP_SHMEM8_4K_POOL':3,'NULL_POPP_TOPOLOGY':0x10c68,
        'NULL_COPP_TOPOLOGY':0x10312,'ASM_END_POINT_DEVICE_MATRIX':0}
    for k,v in constants.items():check(tv.define(apr,k)==v,'wrong APR value '+k)
    tokens(apr,'u8 shared_ch_mapping[AFE_PORT_MAX_AUDIO_CHAN_CNT];','u32 enc_framesotal_size;','u32 offset;')
    tokens(src('audio-kernel/asoc/msm-dai-q6-v2.c'),'case SLIMBUS_0_TX:', 'shared_ch_mapping')
    for name,key in [('q6afe','AFE_PARAM_ID_SLIMBUS_CONFIG'),('q6asm','ASM_DATA_EVENT_READ_DONE_V2'),('q6adm','ADM_CMD_DEVICE_OPEN_V5')]:
        tokens(src('audio-kernel/dsp/'+name+'.c'),key)
    data=cap.emit({'tx_'+k:v for k,v in rows.items()}).replace(b'P1_TAVIL_TABLES_H',b'P1_TAVIL_TX_H').replace(
        b'tavil_capture.py',b'tavil_tx.py')
    data=re.sub(rb'struct p1_wcd_step \{.*?\};\n',b'#include "p1-tavil-tables.h"\n',data)
    extra=[]
    for key,vs in [('path',paths),('ifd',ifd)]:
        extra.append('static const uint16_t p1_tx_'+key+'[2][4] = {')
        extra.extend('    {'+','.join(hex(k) for k in row)+'},' for row in vs)
        extra.append('};')
    extra.append('static const uint8_t p1_tx_def[3] = {'+','.join(hex(x) for x in channel)+'};')
    data=data.replace(b'#endif',('\n'.join(extra)+'\n#endif').encode())
    return data,dict(revision=refs.REV,source_blobs=hashes,clock_reference=history['coverage']['analysed_sha256'],
        route=codes,afe=0x4001,channels=2,rate=48000,bits=16,period_frames=960,shared_mask=sum(1<<i for i in ports),
        ifd=ifd,definition=channel,apr=constants,generated_sha256=hashlib.sha256(data).hexdigest(),capture_verified=False)

def verify():
    data,r=generate()
    check(HEADER.resolve()==HEADER and HEADER.read_bytes()==data,'changed TX tables')
    return r


def decode(t,clock):
    """Parse both failed attempts and complete captures without treating silence as proof."""
    types={
        'P1amic: chan':'step op tid reply status',
        'P1amic: irq':'phase pending/2 source/2',
        'P1amic: bus':'code stage ifd reg mask want got page header tid',
        'P1amic: values':'reads writes pages sent replies checks commands ack nack',
        'P1amic: end':'step conn early live pcm closed remove restored off us',
        'P1pcm: progress':'periods frames peak/2 nonzero/2 diff vary/2 us',
        'P1pcm: reject':'stage service command answered opcode size status',
        'P1pcm: event':'code port op length address shape status',
        'P1pcm: end':'stage sent events consumed frames layout fault rollback reserved energy/2',
    }
    seen={k:[] for k in types};seq=[]
    l=t.find('P1tavil: done');r=t.find('P1wcd: stop')
    for line in re.finditer(r'^P1(?:amic|pcm): [^\r\n]*',t,re.M):
        if line[0]=='P1pcm: reserved buffer released after DSP shutdown':
            check(line.start()>r,'premature DMA release')
            continue
        k=' '.join(line[0].split()[:2])
        check(k in types and 0<l<line.start()<r,'unrecognised TX record or order')
        fields=types[k].split();items=line[0][len(k)+1:].split()
        check(len(items)==len(fields),'partial TX record')
        row={}
        for f,x in zip(fields,items):
            name=f.split('/')[0];pair=f.endswith('/2')
            label,sep,value=x.partition('=')
            check(sep and label==name and re.fullmatch(r'\d+/\d+' if pair else r'\d+',value),'bad TX field')
            num=list(map(int,value.split('/')))
            check(max(num)<(1<<64 if name in ('us','energy') else 1<<32),'TX field overflow')
            row[name]=num if pair else num[0]
        seen[k].append(row);seq.append(k)
    check(t.count('P1amic:')+t.count('P1pcm:')==len(seq)+t.count('P1pcm: reserved buffer released after DSP shutdown'),
          'unparsed TX records')
    if not seq:
        check(not clock and r>=0,'missing TX transaction')
        return dict(attempted=False,pcm_transport_verified=False,dual_channel_activity=False)
    def one(key):
        check(len(seen[key])==1,'missing or repeated '+key)
        return seen[key][0]
    bus=one('P1amic: bus');v=one('P1amic: values');end=one('P1amic: end')
    msgs=seen['P1amic: chan'];irq=seen['P1amic: irq'];progress=seen['P1pcm: progress']
    check(seq[-3:]==['P1amic: bus','P1amic: values','P1amic: end'] and bus['code']<14 and
          bus['stage']<=15 and bus['ifd']<=1 and bus['page']<256 and bus['reg']<65536 and
          end['step']<=13 and end['conn']<=2 and max(end[k] for k in ('early','live','remove'))<=3 and
          max(end[k] for k in ('pcm','closed','restored','off'))<=1 and
          len(irq)<=2 and all(a['phase']==i and max(a['pending']+a['source'])<256 for i,a in enumerate(irq)),
          'inconsistent TX state')
    check(len(msgs)<=8 and all(7<=q['tid']<=254 and q['reply']<=1 and
          ((q['status']<=255) if q['reply'] else q['status']==256) for q in msgs) and
          v['ack']==sum(bool(q['status']&32) for q in msgs) and
          v['ack']+v['nack']==sum(q['reply'] for q in msgs)<=v['commands']<=len(msgs) and
          v['pages']<=v['writes'] and v['sent']<=v['reads']+v['writes']+v['commands'] and
          v['replies']<=v['reads']+v['commands'],'inconsistent TX bus')
    if not bus['code']:
        check(v['replies']==v['reads']+v['commands'] and v['sent']==v['replies']+v['writes'] and
            v['commands']==len(msgs)==v['ack']+v['nack'] and end['off'] and not bus['page'] and not bus['ifd'],
            'incomplete codec power off')
    responses=seen['P1pcm: reject'];faults=seen['P1pcm: event']
    pcm=one('P1pcm: end') if seen['P1pcm: end'] else None
    check(len(progress)<=3 and len(faults)<=1 and (pcm or not (progress or responses or faults or end['pcm'] or
          end['closed'])),'missing PCM teardown')
    if pcm:
        check(pcm['consumed']<=pcm['events']<=pcm['sent']<=150 and pcm['stage']<=12 and pcm['layout']<=2 and
            pcm['frames']==960*pcm['consumed'] and len(progress)==pcm['consumed']//50 and
            max(pcm['energy'])<=32768**2*pcm['frames'] and pcm['reserved']<=1 and pcm['rollback']<32 and
            bool(pcm['rollback'])!=bool(end['closed']) and (not pcm['reserved'] or pcm['rollback']&16) and
            pcm['fault']==(faults[0]['code'] if faults else 0) and (not faults or 1<=pcm['fault']<=5),
            'inconsistent PCM accounting')
    for i,q in enumerate(progress):
        check(q['periods']==50*(i+1) and q['frames']==960*q['periods'] and
              max(q['peak'])<=32768 and max(q['nonzero']+[q['diff']])<=q['frames'] and max(q['vary'])<=q['periods'] and
              q['us']<5000000,'invalid PCM statistics')
        last=progress[i-1] if i else dict(peak=[0,0],nonzero=[0,0],vary=[0,0],diff=0,us=0)
        check(q['us']>last['us'] and 0<=q['diff']-last['diff']<=48000 and
            all(q['peak'][ch]>=last['peak'][ch] and 0<=q['vary'][ch]-last['vary'][ch]<=50 and
                0<=q['nonzero'][ch]-last['nonzero'][ch]<=48000 for ch in (0,1)),'PCM counters reversed')
    if end['pcm']:
        check(pcm and pcm['stage']==12 and pcm['sent']==pcm['events']==pcm['consumed']==150 and
              pcm['layout'] in (1,2) and len(progress)==3 and end['conn']==2 and end['live']==3 and
              end['us']>=progress[-1]['us']+300000,'incomplete PCM capture')
        last=progress[-1]
        for ch,energy in enumerate(pcm['energy']):
            peak=last['peak'][ch];n=last['nonzero'][ch]
            check(bool(n)==bool(peak) and max(peak*peak,n)<=energy<=n*peak*peak,'invalid channel energy')
    clean=bool(clock and end['pcm'] and end['closed'] and end['restored'] and end['off'] and end['remove']==3
               and not (responses or faults or bus['code']) and not pcm['reserved'] and end['step']==13)
    if clean:
        check([(m['step'],m['op']) for m in msgs]==[(7,0),(7,1),(8,2),(8,3),(11,2),(11,3),(14,4),(14,3)] and
            all(m['reply'] and (m['status']&32 or i in (2,3)) for i,m in enumerate(msgs)) and
            end['early']==sum(1<<i for i,q in enumerate(msgs[2:4]) if q['status']&32) and
            len(irq)==2 and seq[:6]==['P1amic: chan']*4+['P1amic: irq','P1amic: chan'] and
            seq[6:-3]==['P1amic: chan']+['P1pcm: progress']*3+['P1amic: irq','P1pcm: end']+['P1amic: chan']*2,
            'unverified live channel order')
    realtime=bool(clean and 2500000<=progress[-1]['us']<=3500000)
    activity=bool(realtime and progress[-1]['diff'] and all(q['vary']==[q['periods']]*2 for q in progress) and
                  all(pcm['energy']))
    return dict(attempted=True,bus=bus,transactions=v,state=end,manager=msgs,port_status=irq,progress=progress,
        pcm=pcm,command_rejections=responses,read_failures=faults,pcm_transport_verified=clean,
        realtime=realtime,dual_channel_activity=activity,physical_source_verified=False,
        media_service_verified=False,raw_pcm_saved=False)

if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser();ap.add_argument('action',choices=('emit','verify'))
    if ap.parse_args().action=='emit':
        data,r=generate()
        check(HEADER.resolve()==HEADER,'unexpected header path')
        HEADER.write_bytes(data);write_json(REPORT,r)
    r=verify();print('TX bus, codec, APR',r['definition'],r['rate'],r['channels'],len(r['source_blobs']))
