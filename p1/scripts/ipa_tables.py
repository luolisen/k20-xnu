"""IPA 4.1 vendor source checks and aggregate-only EE0 evidence."""
from pathlib import Path
import json,re
from snapshot import ROOT,check
from pack_ram import S
import board_refs,ipa_inputs,store_recovery

def references():
    prefix='drivers/platform/msm/ipa/ipa_v3/'
    names=[prefix+p for p in ('ipa_utils.c','ipahal/ipahal_reg.c','ipahal/ipahal_reg_i.h',
        'ipahal/ipahal.c','ipahal/ipahal_i.h','ipahal/ipahal_fltrt.c')]
    names+=['include/linux/ipa.h','include/uapi/linux/msm_ipa.h','drivers/platform/msm/gsi/gsi.h',prefix+'ipa.c','drivers/dma/qcom/gpi.c']
    utils,reg,bits,imm,wire,flt,api,clients,gsi,drv,gpi=[board_refs.source(n).read_text() for n in names]
    check('return 0x00040000;' in reg.split('u32 ipahal_get_reg_base(void)')[1].split('}')[0]
          and 'memcpy(&ipahal_reg_objs[i+1][j]' in reg,'IPA register inheritance')
    endpoints={'INIT_CFG':0x808,'INIT_NAT':0x80c,'INIT_HDR':0x810,'INIT_HDR_EXT':0x814,
        'INIT_HDR_METADATA_MASK':0x818,'INIT_MODE':0x820,'INIT_AGGR':0x824,
        'INIT_HOL_BLOCK_EN':0x82c,'INIT_DEAGGR':0x834,'INIT_RSRC_GRP':0x838,
        'INIT_SEQ':0x83c,'STATUS':0x840}
    for k,v in endpoints.items():
        name='IPA_ENDP_'+k+'_n'
        parts=reg.split('[IPA_HW_v4_0]['+name+']')
        check(len(parts)==2 and '[IPA_HW_v4_1]['+name+']' not in reg,'endpoint definition '+k)
        fields=parts[1].split('}')[0]
        values=[int(n,0) for n in re.findall(r'(?<!\w)(?:0x[\da-fA-F]+|\d+)\b',fields)]
        limits=(10,23) if k in ('INIT_HDR_METADATA_MASK','INIT_HOL_BLOCK_EN') else (
               (0,10) if k in ('INIT_MODE','INIT_NAT','INIT_DEAGGR','INIT_SEQ') else (0,23))
        check(values[-5:]==[v,0x70,*limits,1],'unsupported direction or offset '+k)
    for name,origin,value in [('IPA_ROUTE','3_0',0x48),('IPA_SHARED_MEM_SIZE','3_0',0x54),
        ('IPA_SW_AREA_RAM_DIRECT_ACCESS_n','3_0',0x7000),('IPA_FILT_ROUT_HASH_FLUSH','4_0',0x14c)]:
        which=[(ver,body) for ver,body in re.findall(r'\[IPA_HW_v(\d_\d)\]\['+name+r'\]\s*=\s*\{([^}]*)\}',reg)
               if '3_0'<=ver<='4_1']
        check(which and which[-1][0]==origin and int(re.search(r'0x[0-9a-fA-F]+',which[-1][1])[0],16)==value,
              'unexpected IPA register '+name)
    macros={k:int(v,0) for k,v in re.findall(r'#define\s+(IPA_\w+_SHFT)\s+(0x[0-9a-fA-F]+|\d+)\b',bits)}
    for name,n in {'ROUTE_ROUTE_DEF_PIPE':1,'ROUTE_ROUTE_FRAG_DEF_PIPE':17,'ROUTE_ROUTE_DEF_RETAIN_HDR':24,
                   'ENDP_INIT_MODE_n_DEST_PIPE_INDEX':4,'ENDP_INIT_AGGR_n_AGGR_SW_EOF_ACTIVE':21,
                   'ENDP_INIT_AGGR_n_AGGR_TYPE':2,'ENDP_INIT_AGGR_n_AGGR_BYTE_LIMIT':5,
                   'ENDP_INIT_AGGR_n_AGGR_TIME_LIMIT':10,'ENDP_INIT_HDR_n_HDR_OFST_METADATA_VALID':6,
                   'ENDP_INIT_HDR_n_HDR_OFST_METADATA':7,'ENDP_INIT_HDR_n_HDR_OFST_PKT_SIZE_VALID':19,
                   'ENDP_INIT_HDR_n_HDR_OFST_PKT_SIZE':20,'ENDP_INIT_HDR_EXT_n_HDR_ENDIANNESS':0,
                   'ENDP_INIT_HDR_EXT_n_HDR_TOTAL_LEN_OR_PAD_VALID':1,
                   'ENDP_INIT_HDR_EXT_n_HDR_PAYLOAD_LEN_INC_PADDING':3}.items():
        check(macros['IPA_'+name+'_SHFT']==n,'unexpected field '+name)
    check(sum(1<<macros['IPA_FILT_ROUT_HASH_FLUSH_'+k+'_SHFT'] for k in
        ('IPv4_FILT','IPv4_ROUT','IPv6_FILT','IPv6_ROUT'))==0x1111,'hash flush')
    check(re.search(r'IPA_v4_0_GROUP_UL_DL\s+\(1\)',utils) and
          re.search(r'IPA_DPS_HPS_SEQ_TYPE_DMA_ONLY\s+0x00000000',utils) and
          re.search(r'IPA_DPS_HPS_REP_SEQ_TYPE_2PKT_PROC_PASS_NO_DEC_UCP_DMAP\s+0x00000804',utils) and
          re.search(r'IPA_GENERIC\s*=\s*4',api) and re.search(r'IPA_QCMAP\s*=\s*6',api) and
          'IPA_BASIC,IPA_ENABLE_FRAMING_HDLC,IPA_ENABLE_DEFRAMING_HDLC,IPA_DMA,' in re.sub(r'\s','',api),
          'endpoint modes')
    check('cl < IPA_CLIENT_MAX' in utils and 'IPA_CLIENT_MAX (IPA_CLIENT_APPS_WAN_COAL_CONS + 1)' in clients,
          'vendor filter scope')
    pipes=set()
    for name,body in re.findall(r'\[IPA_4_1\]\[(IPA_CLIENT_\w+)\]\s*=\s*\{([^}]+)\}',utils):
        if re.match(r'\s*true\s*,\s*\w+\s*,\s*true\s*,',body):
            check(name in clients,'filter client not found')
            pipes.add(int(re.search(r'\{\s*(\d+)\s*,',body)[1]))
    check(sorted(pipes)==[0,1,2,3,6,7,8,9] and '(ep_bitmap << 1) & ~0x1' in flt
          and 'bitmap |= (1U << pipe_num)' in utils,'filter bitmap including vendor test clients')
    part=utils.split('struct ipa3_mem_partition ipa_4_1_mem_part = {')[1].split('};')[0]
    layout={k:int(v,0) for k,v in re.findall(r'\.(\w+)\s*=\s*(0x[\da-fA-F]+|\d+)',part)}
    for i,name in enumerate(('v4_flt_hash','v4_flt_nhash','v6_flt_hash','v6_flt_nhash',
                            'v4_rt_hash','v4_rt_nhash','v6_rt_hash','v6_rt_nhash')):
        check(layout[name+'_ofst']==0x288+i*0x80 and layout[name+'_size']==0x78,'table geometry '+name)
    check(layout['v4_rt_num_index']==layout['v6_rt_num_index']==15 and layout['modem_hdr_ofst']==0x688
          and layout['modem_hdr_size']==0x140 and layout['modem_hdr_proc_ctx_ofst']==0x7d0,'header geometry')
    commands={'IP_V4_FILTER_INIT':3,'IP_V6_FILTER_INIT':4,'IP_V4_ROUTING_INIT':7,'IP_V6_ROUTING_INIT':8,'HDR_INIT_LOCAL':9}
    for name,opcode in commands.items():
        defs=re.findall(r'\[IPA_HW_v(\d_\d)\]\[IPA_IMM_CMD_'+name+r'\]\s*=\s*\{[^}]*?,\s*(\d+)\s*\}',imm)
        check([(v,int(n)) for v,n in defs if v<='4_1']==[('3_0',opcode)],'command opcode '+name)
        body=wire.split('struct ipa_imm_cmd_hw_'+name.lower()+' {')[1].split('}')[0]
        fields=re.findall(r'u64 (\w+):(\d+);',body)
        want='hdr_table_addr:64 size_hdr_table:12 hdr_addr:16 rsvd:4' if opcode==9 else (
              'hash_rules_addr:64 hash_rules_size:12 hash_local_addr:16 nhash_rules_size:12 nhash_local_addr:16 rsvd:8 nhash_rules_addr:64')
        check(' '.join(':'.join(f) for f in fields)==want,'IPA payload layout '+name)
    check('GSI_RE_IMMD_CMD = 0x3' in gsi and 'GSI_RE_XFER = 0x2' in gsi,'GPI TRE opcodes')
    check('GSI_RE_NOP = 0x4' in gsi and 'GSI_XFER_COMPL_TYPE_GCI 0x28' in gsi and
          'XFER_COMPLETE_EV_TYPE = 0x22' in gpi,'GPI completion definitions')
    check('IPA_ENDP_INIT_HDR_METADATA_MASK_n_METADATA_MASK_BMSK 0xffffffff' in bits,'metadata field is not 32 bits')
    order=['sys_in.client = IPA_CLIENT_APPS_CMD_PROD;','->ipa_init_hdr();','->ipa_init_rt4();',
           '->ipa_init_rt6();','->ipa_init_flt4();','->ipa_init_flt6();','ipa3_setup_exception_path()',
           'sys_in.client = IPA_CLIENT_APPS_LAN_CONS;']
    for token in order:
        check(token in drv,'vendor init order '+token)
        drv=drv.split(token,1)[1]
    facts=dict(revision=board_refs.REV,blobs={n:board_refs.FILES[n] for n in names},
               ep_offsets=endpoints,commands=commands,filter_pipes=sorted(pipes),
               filter_words=len(pipes)+1,filter_bitmap=sum(2<<p for p in pipes),
               route_words=15,sram_first=0x280,sram_end=0x7d0)
    return facts

def verify():
    ipa_inputs.verify_pairs()
    prev=json.loads((ROOT/'evidence/p1/ios-56.json').read_text())
    ipa=prev['ipa']
    check(prev['run']=='20261219T225826Z' and prev['complete_final_log'] and prev['returned_store']['installed_slot_verified']
          and not prev['kernel_panic_in_received_log'] and ipa['pair_probe']['complete'] and ipa['pas_stopped']
          and ipa['streams_detached'] and ipa['votes_restored'] and ipa['disabled_bank_verified']
          and ipa['shared_bytes']==10240 and ipa['restricted_bytes']==0,'require trial 56 DMA ownership evidence')
    facts=references()
    store_recovery.write_json(ROOT/'evidence/p1/ipa-tables-inputs.json',facts)
    return facts
if __name__=='__main__':print('validated IPA 4.1 filter pipes',verify()['filter_pipes'])

def evidence(text):
    def parse(pattern,keys):
        rows=sorted(set(re.findall(r'p1data: '+pattern,text)))
        return [dict(zip(keys.split(),[int(k,0) for k in row])) for row in rows]
    starts=parse(r'start index=(\d+) ch=(\d+) posted=(\d+) ok=(\d+)','index ch posted ok')
    commands=parse(r'immediate op=(\d+) done=(\d+) code=(\d+) events=(\d+) ok=(\d+) error=(0x[0-9a-f]+|0)',
        'op done code events ok error')
    commands.sort(key=lambda r:r['events'])
    words=parse(r'SRAM words=(\d+) matched=(\d+) guards=(\d+) bad_index=(\d+)','words matched guards first_mismatch_or_end')
    restored=parse(r'SRAM restored=(\d+) changed=(\d+)','words changed')
    prepared=parse(r'prepared probe=(\d+) commands=(\d+) events=(\d+) registers=(\d+)','probe commands events registers')
    end=parse(r'end ee=(\d+) endpoints=(\d+) sram=(\d+) hw=(\d+) completed=(\d+) wan_tx=(\d+) wan_rx=(\d+)',
               'ee endpoints sram hw completed wan_tx wan_rx')
    failures=parse(r'failed step=(\d+) commands=(\d+) events=(\d+) errors=(\d+)','step commands events errors')
    rings=[]
    for row in sorted(set(re.findall(r'p1ring: (accepted|rejected) ch=(\d+) id=(\d+) code=(\d+) type=(\d+) bytes=(\d+)(?: ptr_match=(\d+) seq=(\d+))?',text))):
        rings.append(dict(accepted=row[0]=='accepted',**dict(zip('ch id code type length pointer_match seq'.split(),
            [int(k) if k else None for k in row[1:]]))))
    rings.sort(key=lambda r:-1 if r['seq'] is None else r['seq'])
    valid_rings=len(rings)==5 and all(r['accepted'] and r['ch']==r['id']==4 and r['code'] in (1,2)
        and r['type']==0x23 and r['length']==r['pointer_match']==1 and r['seq']==i for i,r in enumerate(rings))
    ee=ipa_inputs.pair_evidence(text)
    valid_commands=(
        [c['op'] for c in commands]==[9,7,8,3,4] and
        all(c['done']==c['ok']==1 and c['events']==n and c['code'] in (1,2) and not c['error']
            for n,c in enumerate(commands,1)))
    ok=(valid_rings and starts==[dict(index=0,ch=4,posted=0,ok=1),dict(index=1,ch=5,posted=15,ok=1)] and
        valid_commands and
        words==[dict(words=340,matched=340,guards=20,first_mismatch_or_end=340)] and
        len(restored)==1 and restored[0]['words']==340 and 0<restored[0]['changed']<=340 and
        prepared==[dict(probe=1,commands=5,events=5,registers=19)] and
        end==[dict(ee=1,endpoints=1,sram=1,hw=1,completed=5,wan_tx=0,wan_rx=0)] and not failures and
        ee['setup']==[dict(index=i,id=n,ring=i,ch=1,ev=1,ok=1) for i,n in enumerate((4,5,3,6))] and
        ee['release']==[dict(index=i,ch=0,ev=0,ok=1,errors=0) for i in range(4)] and
        ee['cleanup']==[dict(clean=1,owned=0,masks=1,hw=0,error_irq=0)] and
        'p1data: isolated tables=1' in text and 'p1data: isolated tables=0' not in text and
        'p1gsi: complete and SMMU fault-free' in text and 'p1data: register mismatch' not in text and
        'p1data: restoration mismatch' not in text)
    full_masks=parse(r'full-width offset=(0x[0-9a-f]+) mask=(\d+)','offset allowed')
    return dict(ring_events_verified=valid_rings,commands_verified=valid_commands,ring_events=rings,full_masks=full_masks,starts=starts,commands=commands,sram=words,sram_restored=restored,prepared=prepared,
                end=end,failures=failures,release=ee['release'],masks=ee['cleanup'],complete=bool(ok))
