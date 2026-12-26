"""Preflight and numerical evidence for the Raphael IPA cold handshake.
No user credentials, subscriber identifiers, data packets or private rule fields.
"""
import json,re
from snapshot import ROOT,check
import board_refs,ipa_tables,ipa_inputs,store_recovery

def references():
    prefix='drivers/platform/msm/ipa/ipa_v3/'
    names=[prefix+k for k in ('ipa_qmi_service.c','ipa_qmi_service_v01.c','ipa_utils.c','ipa_i.h','ipa.c')]
    names.append('include/uapi/linux/ipa_qmi_service_v01.h')
    svc,wire,utils,defs,drv,api=[board_refs.source(n).read_text() for n in names]
    expected={'IPA_Q6_SVC_VERS':1,'IPA_A5_SVC_VERS':1,'IPA_A5_SERVICE_SVC_ID':49,
        'IPA_A5_SERVICE_INS_ID':1,'IPA_Q6_SERVICE_SVC_ID':49,'IPA_Q6_SERVICE_INS_ID':2,
        'QMI_SEND_REQ_TIMEOUT_MS':60000,'IPA_SMP2P_OUT_CLK_RSP_CMPLT_IDX':0,
        'IPA_SMP2P_OUT_CLK_VOTE_IDX':1,'IPA_SMP2P_SMEM_STATE_MASK':3}
    for key,num in [('INDICATION_REGISTER_REQ',32),('INIT_MODEM_DRIVER_REQ',33),
                    ('MASTER_DRIVER_INIT_COMPLETE_IND',34),('INIT_MODEM_DRIVER_CMPLT_REQ',53),
                    ('INIT_MODEM_DRIVER_CMPLT_REQ_MAX_MSG_LEN',4)]:
        expected['QMI_IPA_'+key+'_V01']=num
    for key,value in expected.items():
        found=re.findall(r'^#define\s+'+key+r'\s+(0x[\da-fA-F]+|\d+)\b',svc+'\n'+defs+'\n'+api,re.M)
        check([int(n,0) for n in found]==[value],'missing IPA definition '+key)
    check('req.is_ssr_bootup_valid = false;' in svc and 'req.is_ssr_bootup_valid = true;' in svc
          and 'ipa3_qmi_ctx->client_sq, sq' in svc and 'if (ipa3_qmi_indication_fin)' in svc and
          'IPA_SMP2P_OUT_CLK_VOTE_IDX' in drv and 'IPA_SMP2P_OUT_CLK_RSP_CMPLT_IDX' in drv,'cold boot policy')
    part=wire.split('ipa3_init_modem_driver_cmplt_req_msg_data_v01_ei[] = {')[1].split('};')[0]
    check('QMI_UNSIGNED_1_BYTE' in part and '0x01' in part and 'status)' in part and 'QMI_OPT_FLAG' not in part,
          'required uC completion')
    part=wire.split('ipa3_indication_reg_req_msg_data_v01_ei[] = {')[1].split('};')[0]
    check(re.findall(r'tlv_type\s*=\s*(0x[0-9a-f]+)',part)==['0x10','0x10','0x11','0x11','0x12','0x12']
          and part.count('QMI_UNSIGNED_1_BYTE')==part.count('QMI_OPT_FLAG')==3,'register optional fields')
    check(all(k in part for k in ('master_driver_init_complete)','data_usage_quota_reached)','ipa_mhi_ready_ind)'))
          and 'data_usage_quota_reached_valid' in api and 'originated from the Master' in api,'optional indication meaning')
    part=utils.split('struct ipa3_mem_partition ipa_4_1_mem_part = {')[1].split('};')[0]
    layout={k:int(v,0) for k,v in re.findall(r'\.(\w+)\s*=\s*(0x[\da-fA-F]+|\d+)',part)}
    fields=dict(v4_modem_rt_index_hi=7,v6_modem_rt_index_hi=7,modem_hdr_proc_ctx_size=0x200,
        modem_hdr_proc_ctx_ofst=0x7d0,modem_comp_decomp_size=0,modem_ofst=0x13f0,modem_size=0x100c,
        stats_quota_ofst=0xc30,stats_quota_size=0x60,stats_drop_ofst=0x13d0,stats_drop_size=0x20)
    for key,v in fields.items():check(layout[key]==v,'wrong modem layout '+key)
    return dict(revision=board_refs.REV,blobs={k:board_refs.FILES[k] for k in names},fields=fields,definitions=expected)

def verify():
    ipa_tables.verify()
    doc=json.loads((ROOT/'evidence/p1/ios-61.json').read_text())
    i=doc['ipa']
    check(doc['run']=='20261219T231819Z' and doc['complete_final_log'] and doc['springboard_finished']
          and doc['returned_store']['installed_slot_verified'] and not doc['kernel_panic_in_received_log']
          and i['table_probe']['complete'] and not i['failed_stages'] and i['pas_stopped'] and i['streams_detached']
          and i['context_retired'] and i['votes_restored'] and i['fault_routes_verified']==[0,1]
          and i['disabled_bank_verified'],'trial 61 table and teardown evidence required')
    facts=references()
    store_recovery.write_json(ROOT/'evidence/p1/ipa-qmi-inputs.json',facts)
    return facts

def verify_wan():
    verify()
    doc=json.loads((ROOT/'evidence/p1/ios-63.json').read_text())
    ipa=doc['ipa']
    check(doc['run']=='20261219T232531Z' and doc['complete_final_log'] and doc['springboard_finished']
          and doc['returned_store']['installed_slot_verified'] and not doc['kernel_panic_in_received_log']
          and ipa['qmi']['complete'] and not ipa['qmi']['wan_requested'] and not ipa['failed_stages']
          and ipa['pas_stopped'] and ipa['streams_detached'] and ipa['votes_restored']
          and ipa['context_retired'] and ipa['fault_routes_verified']==[0,1] and ipa['disabled_bank_verified'],
          'trial 63 QMI handshake and teardown evidence required')

def profile(cmd,wan=False,rf=0):
    fields=cmd.split()
    keys=[f.split('=',1)[0] for f in fields]
    required={'ufs=2','ufs_write=0','p1_rmtfs=1','modem=0','ipa_preboot=6','adsp=0','wifi=1','chg=0'}
    check(rf in (0,1,2) and (not rf or wan) and
          ([f'p1_rf={rf}'] if rf else [])==[f for f in fields if f.startswith('p1_rf')] and
          not any(f.startswith(('uim_','wifi_join','p1_reg','wds')) for f in fields) and
          len(set(keys))==len(fields) and required<=set(fields) and
          all(not f.startswith(('p1_bus','p1_md','p1_gen','var_hfs','ufs_native','p1_gsi','cam',
              'modem_','loader_return_after','p1_cut','p1_sectors','rd=')) for f in fields)
          and (['p1_wan=1'] if wan else [])==[f for f in fields if f.startswith('p1_wan')],'unsafe QMI profile')

def evidence(text,wan=False):
    def rows(pattern,keys):
        m=sorted(set(re.findall(r'p1qmi: '+pattern+r'(?=\s|$)',text)))
        return [dict(zip(keys.split(),map(int,row))) for row in m]
    states=rows(r'state peer=(\d+) published=(\d+) service=(\d+) gsi=(\d+) smp2p=(\d+) registered=(\d+) accepted=(\d+) indicated=(\d+) uc=(\d+) wan=(\d+)',
        'peer published service gsi smp2p registered accepted indicated uc wan')
    regs=rows(r'registration explicit=(\d+) interest=(\d+) reply=(\d+)','explicit interest reply')
    responses=rows(r'init response result=(\d+) error=(\d+) matched=(\d+)','result error matched')
    completed=rows(r'modem completion status=(\d+) reply=(\d+)','status reply')
    indications=rows(r'master indication sent=(\d+) uc_at_send=(\d+)','sent uc_at_send')
    stops=rows(r'stop withdrawn=(\d+) handshake=(\d+) wan=(\d+) failed=(\d+)','withdrawn handshake wan failed')
    failures=sorted(set(map(int,re.findall(r'p1qmi: failed cause=(\d+)',text))))
    tables=ipa_tables.evidence(text)
    ee=ipa_inputs.pair_evidence(text)
    ready=('p1qmi: published service=49 version=1 instance=1' in text and
           'p1qmi: peer service=49 version=1 instance=2' in text and
           'p1qmi: cold init bytes=154 ssr=0' in text and
           'p1qmi: handshake complete=1 wan_allowed=%d'%wan in text and
           len(regs)==1 and regs[0]['interest']==regs[0]['reply']==1 and
           responses==[dict(result=0,error=0,matched=1)] and completed==[dict(status=1,reply=1)]
           and len(indications)==1 and indications[0]['sent']==1 and not failures
           and 'p1qmi: invalid completion' not in text and 'p1ring: rejected' not in text
           and 'p1data: failed' not in text and not tables['failures']
           and tables['prepared']==[dict(probe=0,commands=5,events=5,registers=19)]
           and tables['commands_verified'] and tables['ring_events_verified'])
    expected=[dict(index=i,ch=k,posted=n,ok=1) for i,(k,n) in enumerate([(4,0),(5,15),(3,0),(6,63)])]
    clean=(stops==[dict(withdrawn=1,handshake=1,wan=int(wan),failed=0)] and
         tables['starts']==(expected if wan else expected[:2]) and
         tables['end']==[dict(ee=1,endpoints=1,sram=1,hw=1,completed=5,wan_tx=0,wan_rx=63 if wan else 0)] and
         ee['release']==[dict(index=i,ch=0,ev=0,ok=1,errors=0) for i in range(4)] and
         ee['cleanup']==[dict(clean=1,owned=0,masks=1,hw=0,error_irq=0)] and
         not tables['sram_restored'] and ('p1qmi: WAN channels started=1' in text)==wan)
    cached=rows(r'cached rules=(\d+) reply=(\d+)','count reply')
    requests=rows(r'request msg=(\d+) bytes=(\d+)','message bytes')
    rejected=rows(r'invalid registration tag=(\d+) length=(\d+)','tag bytes')
    optional=rows(r'optional registration tag=(\d+) bytes=(\d+) boolean=(\d+) ignored=(\d+)','tag bytes boolean ignored')
    released=bool(ee['release']==[dict(index=i,ch=0,ev=0,ok=1,errors=0) for i in range(4)] and
                  ee['cleanup']==[dict(clean=1,owned=0,masks=1,hw=0,error_irq=0)] and len(tables['end'])==1 and
                  all(tables['end'][0][k]==1 for k in ('ee','endpoints','sram','hw')))
    return dict(requests=requests,rejected_registrations=rejected,optional_registrations=optional,
        released=released,wan_requested=wan,states=states,registrations=regs,init_replies=responses,cached_rules=cached,
        modem_complete=completed,master_indications=indications,failures=failures,stop=stops,
        hardware={k:tables[k] for k in ('starts','prepared','commands','ring_events','end','failures','release','masks')},
        handshake=bool(ready),clean=bool(clean),complete=bool(ready and clean))
if __name__=='__main__':print('IPA cold control verified against',verify()['revision'])
