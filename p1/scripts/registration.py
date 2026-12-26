"""DMS observer and temporary NAS registration evidence. No WDS control."""
import re,json
from snapshot import ROOT,check
import modem_refs,ipa_qmi,store_recovery,board_refs,pdc_refs
from ios_images import digest
from pack_ram import S

def prior(n):
    doc=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_text())
    ipa=doc['ipa']
    check(doc['complete_final_log'] and doc['springboard_finished'] and not doc['kernel_panic_in_received_log']
          and doc['installed_source']['data']=='ram' and doc['returned_store']['installed_slot_verified']
          and ipa['qmi']['wan_requested'] and ipa['qmi']['complete'] and ipa['qmi']['released']
          and not ipa['failed_stages'] and ipa['pas_stopped'] and ipa['streams_detached']
          and ipa['votes_restored'] and ipa['context_retired'] and ipa['fault_routes_verified']==[0,1]
          and ipa['disabled_bank_verified'] and doc['wifi_rmtfs_private'] and doc.get('wifi_rmtfs_ram_sectors')
          and doc['wifi_dsp_orderly_stop'] and doc.get('cell')
          and not doc.get('heartbeat_lost') and not doc.get('cold_reset_after_hang')
          and all(not val['registered'] and not val['data'] for val in doc['cell']),'preceding WAN isolation')
    return doc

def modem_fault_inputs():
    names=('arch/arm64/boot/dts/qcom/sm8150.dtsi','drivers/soc/qcom/icnss.c',
           'drivers/soc/qcom/microdump_collector.c','drivers/soc/qcom/subsys-pil-tz.c')
    dt,wlan,dump,pil=[board_refs.source(n).read_text() for n in names]
    check(re.search(r'qcom,smp2p_map_wlan_1_in\s*\{[^}]*<&smp2p_wlan_1_in 0 0>,\s*'
                    r'<&smp2p_wlan_1_in 1 0>;\s*interrupt-names = "qcom,smp2p-force-fatal-error",'
                    r'\s*"qcom,smp2p-early-crash-ind";',dt) and
          re.search(r'qcom,pas-id = <4>;\s*qcom,smem-id = <421>;',dt),'DT modem or early crash source')
    check('fw_crash_indication_handler' in wlan and 'set_bit(ICNSS_FW_DOWN, &priv->state)' in wlan
          and 'qcom,smp2p-early-crash-ind' in wlan and 'qcom_smem_get(QCOM_SMEM_HOST_ANY, d->smem_id' in pil,
          'ICNSS or subsystem crash handler')
    for key,num in [('REASON',421),('DATA',611)]:
        check(re.findall(r'^#define\s+SMEM_SSR_'+key+r'_MSS0\s+(\d+)',dump,re.M)==[str(num)],'SMEM item '+key)
    return dict(revision=board_refs.REV,blobs={n:board_refs.FILES[n] for n in names},early_crash_bit=1,
                mss_pas=4,reason_item=421,microdump_item=611)

def verify(level,audit=None):
    check(level in (1,2) and bool(audit)==(level==2),'select read-only audit or audited temporary registration')
    ipa_qmi.verify_wan()
    check(prior(66)['run']=='20261219T233543Z','wrong WAN baseline')
    ref=modem_refs.verify()
    if audit:
        check(re.fullmatch(r'[0-9]{2,3}',audit),'audit number')
        doc=prior(audit);proof=doc['registration']
        check(proof['test']==1 and proof['audit_passed'] and not proof['sets'] and proof.get('health_monitor') and
              doc.get('manual_return_verified') and doc['kernel_sha256']==digest(S/'build/artifacts/kernel.macho'),
              'same kernel audit with live fault and freshness checks required')
        check(doc['kernel_sha256'] not in (
              '2c20058f18913aa9216e78d774d494330592e2988747c53dab49a1ce80493026',
              '8bd3e39a597a50f50ae37e268d45869752f751c3928f00b16cc69adb5abc0ba1'),
              'MPSS fault observed with this kernel')
        check(proof.get('pdc',{}).get('selection_verified') and not proof.get('observed_qlink_assertion'),
              'platform and software PDC selections require verification before online')
    store_recovery.write_json(ROOT/'evidence/p1/pdc-inputs.json',pdc_refs.verify())
    store_recovery.write_json(ROOT/'evidence/p1/modem-fault-inputs.json',modem_fault_inputs())
    store_recovery.write_json(ROOT/'evidence/p1/modem-protocol-inputs.json',ref)

def evidence(text,level):
    def rows(pattern,keys):
        found={tuple(map(int,m)) for m in re.findall(r'p1rf: '+pattern+r'(?=\s|$)',text)}
        return [dict(zip(keys.split(),r)) for r in sorted(found)]
    samples=rows(r'phase=(\d+) test=(\d+) ready=(\d+) qualified=(\d+) mode=(-?\d+) restrict=(\d+) thermal=(-?\d+) dms=(\d+) bad=(\d+) serving=(\d+) reg=(\d+) cs=(\d+) ps=(\d+) rat=(\d+) signal=(\d+) dbm=(-?\d+) bars=(\d+) stable=(\d+) low=(\d+) reason=(\d+)',
                 'phase test ready qualified mode restriction temperature dms rejected serving registered cs ps rat signal dbm bars stable low reason')
    sets=rows(r'set mode=(\d+) sent=(\d+) restores=(\d+)','mode sent restores')
    matched=sorted(set(map(int,re.findall(r'p1rf: matched set mode=(\d+) result=0',text))))
    end=rows(r'end test=(\d+) phase=(\d+) checked=(\d+) ack=(\d+) confirmed=(\d+) stable=(\d+) restored=(\d+) reads=(\d+) reason=(\d+)',
              'test phase checked acknowledged confirmed stable restored reads reason')
    pairs=rows(r'pair poll=(\d+) serving=(\d+) signal=(\d+) rat=(\d+) dbm=(-?\d+) bars=(\d+) streak=(\d+)',
               'poll serving signal rat dbm bars streak')
    smem=rows(r'smem stage=(\d+) id=(\d+) valid=(\d+) size=(\d+) nonzero=(\d+) changed=(\d+)',
              'stage id valid size nonzero changed')
    faults=rows(r'fault early=(\d+) dms=(\d+) serving=(\d+) signal=(\d+) reg=(\d+) age_ms=(\d+)',
                'early dms serving signal registered age_ms')
    health='p1rf: health paired=1 stale_ms=6500 crash_bit=1' in text
    crash=bool(any(int(v,16 if v.lower().startswith('0x') else 10)&2 for v in re.findall(r'MPSS changed:[^\n]*\bwlan = (0x[0-9a-f]+|[0-9]+);',text,re.I))
               or 'p1rf: fault early=1' in text)
    # Never expose private SSR strings, IDs, file paths or incidental log text.
    qlink=bool(re.search(r'p1rf-private: SSR reason [^\n]{0,100}RFLM@qsf_hl_seq\.c:\d+ Assertion '
                         r'\(rflm_qlnk_ls_retry_cnt < 2\) failed',text))
    lost='THE KERNEL HUNG on core ' in text
    timeout=bool(re.search(r'raphael-sim: service=0x2 msg=0x2[de] timed out',text))
    abort='THE DSP DOES NOT ACKNOWLEDGE THE STOP' in text
    fault=crash or lost or timeout or abort or qlink or 'p1rf: fault ' in text
    owner='p1rf: single QRTR owner test=%d WDS=0 NV=RAM'%level in text
    gated=bool(owner and len(end)==1 and end[0]['test']==level and end[0]['checked'] and
               all(s['test']==level for s in samples) and not any(k in text for k in ('p1rf: DMS rejected','p1rf: DMS malformed')))
    audit=bool(gated and level==1 and not fault and not sets and not matched and end[0]['phase']==1 and
               not any(s['registered']==1 or s['mode']==0 for s in samples) and
               any(s['phase']==1 and s['ready'] and s['qualified']>=3 and s['mode']==1 and s['restriction']!=1 and
                   5<=s['temperature']<=40 and not s['rejected'] and s['serving']>=2 for s in samples))
    ack=bool(owner and level==2 and 0 in matched and dict(mode=0,sent=1,restores=0) in sets)
    online=bool(ack and gated and end[0]['acknowledged'] and end[0]['confirmed'] and
                any(s['phase'] in (3,4) and s['mode']==0 for s in samples))
    actual=[s for s in samples if s['mode']==0 and s['phase'] in (3,4) and s['registered']==1 and s['rat']]
    registered=bool(online and (actual or re.search(r'raphael-sim: network registered=1 radio=\d+ ',text)))
    # Logs contain overlapping ring-buffer snapshots. Counters must advance
    # independently. One cached signal echoed ten times is still one observation.
    def valid(p):
        return p['poll']>0 and p['serving']>0 and p['signal']>0 and p['rat'] in (4,5,8,12) and \
            -150<=p['dbm']<=-30 and 1<=p['bars']<=4
    streak=False
    for i in range(4,len(pairs)):
        group=pairs[i-4:i+1]
        if all(valid(p) for p in group) and [p['streak'] for p in group]==[1,2,3,4,5] and \
            all(b['poll']==a['poll']+1 and b['serving']>a['serving'] and b['signal']>a['signal']
                for a,b in zip(group,group[1:])):streak=True
    restored=bool(gated and level==2 and end[0]['phase']==5 and end[0]['restored'] and
                  end[0]['reads']>=2 and 1 in matched and any(s['mode']==1 and s['sent'] for s in sets) and
                  any(s['phase']==5 and s['mode']==1 and s['low']>=2 for s in samples))
    ui=set(tuple(map(int,v)) for v in re.findall(r'hakios: cellular: (\d+) bars shown \(item \d+; kernel bars (\d+), (-?\d+) dBm, registered (\d+)\)',text))
    shown=sorted({b for b,k,dbm,reg in ui if b==k and 1<=b<=4 and -150<=dbm<=-30 and reg==1})
    unsupported=any(b!=k or not 1<=b<=4 or not -150<=dbm<=-30 or reg!=1 for b,k,dbm,reg in ui)
    primary={key:sorted(set(map(int,re.findall('p1cell: primary '+key+r' item=(\d+)',text)))) for key in ['service','signal']}
    return dict(test=level,owner=owner,sets=sets,matched=matched,end=end,samples=samples,audit_passed=audit,
             pdc=pdc_refs.evidence(text),
             health_monitor=health,dms_online_acknowledged=ack,online_confirmed=online,
             observed_qlink_assertion=qlink,online=online,registered=registered,paired_samples=pairs,
             stable=bool(registered and health and not fault and streak and end[0]['stable']>=5),
             low_power_verified=restored,wlan_early_crash=crash,dms_timeout=timeout,dsp_stop_unacknowledged=abort,
             heartbeat_lost=lost,springboard_setter_bars=shown,status_invalidated='p1rf: status invalidated' in text,
             primary_items=primary,unsupported_bars=unsupported,smem=smem,firmware_faults=faults,
             first_service_only='p1rf: health paired=1 stale_ms=6500 crash_bit=1 first=1' in text)
