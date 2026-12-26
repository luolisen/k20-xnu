"""Validate a Raphael NQ observation against the archived XNUP, raw USB reads and installed return."""
import argparse,hashlib,json,os,re
from snapshot import check,ROOT,PRIVATE
from pack_ram import P,unpack_xnup
from store_recovery import write_json
from camera_cycles import sequences
from field_link import reads
import nfc_inputs

PIN=re.compile(r'P1nfc: pin=(\d+) cfg=(\d+) io=(\d+) irq=(\d+) stable=([01])')
FLAGS={1:'--nfc-pins',2:'--nfc-core',3:'--nfc-normal',4:'--nfc-poll'}
def pins(records):
    table=[]
    for number,row in zip(nfc_inputs.PADS,records[:5],strict=True):
        m=PIN.fullmatch(row)
        check(m and int(m[1])==number and m[5]=='1','incomplete or unstable GPIO record')
        pin,cfg,io,irq,stable=map(int,m.groups())
        check(max(cfg,io,irq)<2**32,'invalid sample')
        table.append(dict(pin=pin,cfg=cfg,io=io,irq=irq,output=bool(cfg&512),level=io&1,
                          interrupt_enabled=bool(irq&1)))
    return table

RX=re.compile(r'P1nci: rx=(\d+) first=(\d+) oid=(\d+) size=(\d+) body=([a-f0-9]+)')
END='mode valid phase attempts tx rx io restored idle core version maker interfaces max'.split()
TOTAL=re.compile('P1nci: '+' '.join(k+r'=(\d+)' for k in END))
def decode_core(frames):
    check(len(frames) in (2,3) and frames[0][:2]==(64,0) and frames[-1][:2]==(64,1),'wrong NCI core order')
    reset=frames[0][2];init=frames[-1][2]
    check(init and not init[0],'NCI init rejected')
    if len(frames)==2:
        check(len(reset)==3 and not reset[0] and reset[1] in (16,17) and not reset[2] and
              len(init)>=17 and len(init)==17+init[5],'NCI 1 core layout')
        version=reset[1];count=init[5];interfaces=list(init[6:6+count]);off=6+count
        maker=init[off+6];ident=init[off+7:off+11]
    else:
        note=frames[1][2]
        check(reset==b'\0' and frames[1][:2]==(96,0) and len(note)>=5 and note[:2]==bytes([2,0]) and
              note[2] in (32,33) and len(note)==5+note[4] and len(init)>=14,'NCI 2 core layout')
        version=note[2];maker=note[3];ident=note[5:];off=5
        interfaces=[];pos=14
        for _ in range(init[13]):
            check(pos+2<=len(init),'missing RF interface')
            interfaces.append(init[pos]);pos+=2+init[pos+1]
        check(pos==len(init),'invalid interface extension')
    check(interfaces and init[off+3],'invalid NCI capabilities')
    return dict(version=version,manufacturer_id=maker,manufacturer_info=ident.hex(),interfaces=interfaces,
        max_control_payload=init[off+3],routing_bytes=int.from_bytes(init[off+1:off+3],'little'),
        logical_connections=init[off],config_kept=True)

def nci(text,mode):
    lines=[s for s in text.splitlines() if 'P1nci:' in s]
    check(lines and text.count('P1nci:')==len(lines) and TOTAL.fullmatch(lines[-1]),'absent or broken NCI summary')
    final=dict(zip(END,map(int,TOTAL.fullmatch(lines[-1]).groups()),strict=True))
    frames=[]
    for i,line in enumerate(lines[:-1],1):
        m=RX.fullmatch(line)
        check(m and int(m[1])==i and len(m[5])==int(m[4])*2 and int(m[4])<=96,'incomplete NCI packet')
        frames.append((int(m[2]),int(m[3]),bytes.fromhex(m[5])))
    check(final['mode']==mode and final['valid']==1 and final['restored']==final['idle']==1 and
          final['rx']==len(frames) and final['core'] in (0,1),'invalid NCI lifecycle')
    data=dict(status=final,core_verified=False,rf_discovery_verified=False,tag_observed=False)
    if final['core']:
        caps=decode_core(frames)
        check(final['tx']==2 and final['phase']==6 and not final['io'] and
              final['version']==caps['version'] and final['maker']==caps['manufacturer_id'] and
              final['interfaces']==len(caps['interfaces']) and final['max']==caps['max_control_payload'] and
              2+len(frames)*2<=final['attempts']<=6+len(frames)*2,'NCI summary differs from payloads')
        data.update(capabilities=caps,core_verified=True)
    elif final['phase']==1 and final['io']==4 and final['attempts']==3 and not (final['rx'] or final['tx']):
        data['failure']='address_nack_on_all_three_reset_attempts'
    else:
        data['failure']='core_not_complete'
    return data

def poll_result(text):
    keys='map requested poll stop ms discovery activation deactivation other tx rx io safe'.split()
    pat='^P1nrf: '+' '.join(k+r'=(\d+)' for k in keys)+'$'
    m=re.search(pat,text,re.M)
    check(m and text.count('P1nrf:')==1,'missing RF event counters')
    d=dict(zip(keys,map(int,m.groups()),strict=True))
    events=sum(d[k] for k in ('discovery','activation','deactivation','other'))
    check(d['ms']<=500 and d['requested']<=1 and d['safe']==1 and max(d['map'],d['poll'],d['stop'])<=256 and
          0<=d['tx']<=3 and events<=d['rx'],'bad RF lifecycle')
    verified=(d['tx']==3 and d['rx']==events+3 and d['requested']==1 and not
              (d['io'] or d['map'] or d['poll'] or d['stop'] or d['other']) and
              (not d['activation'] or d['deactivation']) and (d['ms']==500 or events>0))
    return dict(rf_discovery_verified=bool(verified),poll=d,tag_observed=bool(d['activation'] or d['discovery']),
                tag_data_read=False,core_nfc_verified=False)

def readout(text,info):
    """Validate the userspace round trip without attributing Core NFC support to NCI."""
    from gnss_device import records
    groups=[records(text,k) for k in ('P1nstate','P1nuser','P1cnfc')]
    check(all(len(rows)==1 for rows in groups),'missing or repeated NFC readout')
    extra,client,api=(r[0] for r in groups)
    p=info['poll'];s=info['status']
    check(list(extra)==['abi','interleaved','reset','selected'] and extra['abi']==1 and
          0<=extra['interleaved']<=sum(p[k] for k in ('discovery','activation','deactivation')) and
          not extra['reset'] and not extra['selected'] and info['rf_discovery_verified'],'NQ did not quiesce normally')
    expected={k:s[k] for k in ('core','version','maker','interfaces','max','idle','restored')}
    expected.update({k:v for k,v in p.items() if k!='requested'})
    expected.update({k:v for k,v in extra.items() if k!='selected'})
    check(client==expected and list(api)==['base','ndef','stable','session'] and
          all(api[k] in (-1,0,1) for k in ('base','ndef')) and api['stable']==1 and api['session']==0,
          'NCI kernel and userspace disagree')
    sequence=['P1nstate:','P1nrf:','P1nci: mode=','P1nuser:','P1cnfc:']
    check([text.index(k) for k in sequence]==sorted(text.index(k) for k in sequence),'NCI phase order')
    return dict(abi=1,matching_status=True,unchanged_after_public_queries=True,interleaved=extra['interleaved'],
        emergency_reset=False,helper_api=api,reader_session_started=False,
        scope='Read-only boot result and public Core NFC availability in a diagnostic process. No tag transaction.')

def analyse(text,mode):
    lines=[s for s in text.splitlines() if 'P1nfc:' in s]
    check(mode in FLAGS and text.count('P1nfc:')==len(lines) and
          'System shell "com.apple.springboard" finished startup' in text and 'panic(cpu' not in text,
          'incomplete NQ observation')
    table=pins(lines)
    if mode in (2,3,4):
        check(len(lines)==5 and table==json.loads((ROOT/'evidence/p1/nfc-device-177.json').read_bytes())['pins'],
              'unexpected NCI starting conditions')
        power=[s for s in text.splitlines() if 'P1nq:' in s]
        check(power==(['P1nq: off=1 normal=1 enabled=1 returned=1 ven=3 firm=0 irq=0'] if mode>=3 else []),
              'unverified NQ power sequence')
        info=nci(text,mode)
        if mode==4:
            check(info['core_verified'],'poll before init')
            info.update(poll_result(text))
            if any(k in text for k in ('P1nstate:','P1nuser:','P1cnfc:')):
                info['readout']=readout(text,info)
        else:check('P1nrf:' not in text,'unrequested RF discovery')
        return dict(mode=mode,pins=table,samples=8,stable=True,normal_power_cycle=bool(power),**info)
    check('P1nci:' not in text and mode==1 and lines[5:]==['P1nfc: mode=1 stable=1 samples=8 writes=0'],'unexpected pin probe output')
    return dict(mode=mode,pins=table,samples=8,stable=True,writes=0,controller_identified=False)

def report(n):
    check(1<=n<=999,'trial number')
    e=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    check(re.fullmatch(r'\d{8}T\d{6}Z',e['run']),'bad run name')
    run=PRIVATE/'runs'/e['run'];trial=P/f'out/validated/ios-{n}'
    check(run.resolve()==run and e['manual_return_verified'] and e['installed_source']['data']=='ram' and
          e['returned_store']['installed_slot_verified'] and e['returned_store']['desktop'] and
          e['returned_store']['package']==e['installed_source']['package'] and
          e['complete_final_log'] and e['springboard_finished'] and not e['kernel_panic_in_received_log'] and
          e['returned_store']==json.loads((run/'returned-store.json').read_bytes()),'unverified return')
    x=unpack_xnup((run/'ios.xnup').read_bytes())
    mode=int((run/'nfc-probe').read_text())
    args=x['cmdline'].rstrip(b'\0').decode().split()
    check(mode in FLAGS and (run/'nfc-probe').read_bytes()==f'{mode}\n'.encode() and
          (trial/'trial-args').read_text().splitlines()==['device','--installed',e['installed_source']['package'],
          '--profile','panel','--rtc','--ipa','2','--adaptive',FLAGS[mode]],'unexpected trial profile')
    nfc_inputs.profile(args,mode)
    for key,name,field in [('kernel','kernel.macho','kernel_sha256'),('ramdisk','root-device.apfs','root_sha256')]:
        check(x[key]==(trial/name).read_bytes() and hashlib.sha256(x[key]).hexdigest()==e[field],'NQ trial inputs')
    fs=reads(run,run)
    parts=list(sequences(fs))
    check(len(parts)==1,'missing continuous log')
    raw=parts[0]
    text=raw[:raw.rfind(b'\n')+1].decode('utf8','replace').replace('\r','')
    info=dict(trial=n,run=run.name,kernel_sha256=e['kernel_sha256'],root_sha256=e['root_sha256'],
              coverage=dict(files=len(fs),bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest()),
              returned_store=e['returned_store'],**analyse(text,mode))
    check((b'P1nstate: abi=' in x['kernel'] and mode==4)==('readout' in info),'missing NCI status consumer')
    write_json(ROOT/f'evidence/p1/nfc-device-{n}.json',info)
    return info
if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('trial',type=int)
    print(json.dumps(report(ap.parse_args().trial),indent=2))
