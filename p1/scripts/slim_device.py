"""Validate ADSP SLIMbus transactions against one captured, read-only installed-slot trial."""
import argparse,hashlib,json,os,re
from snapshot import PRIVATE,ROOT,check
from pack_ram import P,unpack_xnup
from store_recovery import write_json
import field_link as link,board_inputs as board,tavil_inputs as tavil

BEGIN=re.compile(r'^P1slim: begin mode=(\d+) service=(\d+) ready=([01])$',re.M)
REPLY=re.compile(r'^P1slim: msg=(\d+) txn=(\d+) sent=(-?\d+) answered=([01]) result=(\d+) error=(\d+) lost=([01]) us=(\d+)$',re.M)
POWER=re.compile(r'^P1slim: active=([01]) inspected=([01]) released=([01])$',re.M)
STATUS=re.compile(r'^P1ngd: valid=([01]) version=(\d+) status=(\d+) cfg=(\d+) laddr=([01]) writes=0$',re.M)
END=re.compile(r'^P1slim: end selected=([01]) close=(-?\d+)(?: power_requests=0)? codec_access=([01])$',re.M)

CAP_PRE=re.compile(r'^P1cap: pre valid=([01]) version=(\d+) status=(\d+) cfg=(\d+) rxq=(\d+) en=(\d+) pending=(\d+)$',re.M)
CAP_DONE=re.compile(r'^P1cap: done code=(\d+) rx=(\d+) master=([01]) report=([01]) sent=([01]) status=(\d+) laddr=([01]) events=(\d+) writes=(\d+) restored=([01]) lost=([01]) us=(\d+)$',re.M)
CAP_CODES=('ok','map_failed','service_lost','unexpected_revision','busy','readback_mismatch',
           'invalid_read','controller_error','malformed_message','master_timeout','tx_timeout',
           'address_timeout','restore_failed')

def capability(t,left,right,inspected):
    before=list(CAP_PRE.finditer(t));after=list(CAP_DONE.finditer(t))
    check(len(before)==len(after)==1 and t.count('P1cap:')==2 and
          left<before[0].start()<before[0].end()<after[0].start()<after[0].end()<right,'invalid capability lifetime')
    pre=dict(zip('valid version status cfg rxq en pending'.split(),map(int,before[0].groups()),strict=True))
    r=dict(zip('code rx master report sent status laddr events writes restored lost us'.split(),
               map(int,after[0].groups()),strict=True))
    check(pre['valid']==inspected and pre['version']<65536 and max(pre.values())<1<<32 and
          r['code']<len(CAP_CODES) and max(x for k,x in r.items() if k!='us')<1<<32 and r['us']<1<<64 and
          not r['events']&0xffffff and r['laddr']<=r['sent']<=r['report']==r['master']<=min(1,r['rx'])
          and (not r['report'] or r['events']&(1<<30)) and (not r['sent'] or r['events']&(1<<31)) and
          (not r['laddr'] or (r['status']!=0xffffffff and r['status']&2)) and
          (not r['lost'] or r['code']==2),'invalid NGD event state')
    if inspected:
        check(pre['version']==514 and max(pre.values())<0xffffffff,'bad NGD preflight')
    if r['writes']:
        check(inspected and pre['status']==1036 and not any(pre[k] for k in ('cfg','en','pending')) and
              (r['restored'] or r['lost'] or r['code']==12) and
              r['writes']>=2+2*r['report']+3*r['restored'],'NGD register ownership')
    else:
        check(not any(r[k] for k in ('rx','events','master','sent','restored','status')) and
              r['code'] in (1,2,3,4,6),'unexplained read-only result')
    if r['code']==0:
        check(r['laddr'] and r['restored'] and not r['lost'] and not r['events']&0x2e000000 and
              r['writes']>=10,'incomplete successful exchange')
    check(r['code']!=9 or not r['master'],'invalid master timeout')
    check(r['code']!=10 or (r['report'] and not r['sent']),'invalid TX timeout')
    check(r['code']!=11 or (r['sent'] and not r['laddr']),'invalid address timeout')
    return dict(pre=pre,result=CAP_CODES[r['code']],**r)

PIN=re.compile(r'^P1tavil: pin valid=([01]) cfg=(\d+) io=(\d+) irq=(\d+) writes=([04])$',re.M)
QUERY=re.compile(r'^P1tavil: query part=([01]) code=(\d+) issued=([01]) sent=([01]) reply=([01]) la=(\d+)$',re.M)
ID=re.compile(r'^P1tavil: done code=(\d+) reads=(\d+) good=(\d+) page=(\d+) id=(\d+) known=([01]) bus_writes=(\d+) events=(\d+) codec_writes=0$',re.M)
TV_CODES=('ok','absent','service_lost','busy','controller_error','short_message','timeout','mismatched_reply',
          'page_not_zero','skipped')

def decode_tavil(t,left,right,access,wake=False):
    pins=list(PIN.finditer(t));rows=list(QUERY.finditer(t));done=list(ID.finditer(t))
    check(len(pins)==len(done)==1 and 1<=len(rows)<=2 and t.count('P1tavil:')==2+len(rows) and
          left<pins[0].start()<rows[0].start()<=rows[-1].start()<done[0].start()<right,'incomplete Tavil exchange')
    pin=dict(zip('valid cfg io irq writes'.split(),map(int,pins[0].groups()),strict=True))
    check(max(pin.values())<1<<32 and (not pin['valid'] or max(pin.values())<0xffffffff),'invalid reset pin')
    pin.update(function=pin['cfg']>>2&15,output_enabled=bool(pin['cfg']&512),input_bit=pin['io']&1,
               output_bit=pin['io']>>1&1,irq_enabled=bool(pin['irq']&1))
    check(pin['writes']==4*int(wake) and (not wake or
         (pin['valid'],pin['cfg'],pin['io'],pin['irq'])==(1,705,3,226)),'unexpected reset state')
    parts=[]
    for i,q in enumerate(rows):
        v=dict(zip('part code issued sent reply la'.split(),map(int,q.groups()),strict=True))
        check(v['part']==i and v['code']<len(TV_CODES) and v['sent']<=v['issued'] and v['reply']<=v['issued'] and
              (v['code'] not in (0,1) or (v['sent'] and v['reply'])) and
              (0<v['la']<255 if not v['code'] else v['la']==255) and
              (not i or parts[0]['code'] in (0,1)),'inconsistent Tavil address')
        parts.append(v)
    r=dict(zip('code reads good page id known bus_writes events'.split(),map(int,done[0].groups()),strict=True))
    have=len(parts)==2 and all(not v['code'] for v in parts) and parts[0]['la']!=parts[1]['la']
    check(r['code']<len(TV_CODES) and max(r.values())<1<<32 and not r['events']&0xffffff and
          0<=r['good']<=r['reads']<=5 and bool(r['reads'])==bool(access) and
          (not r['reads'] or have) and (r['page']==256 if not r['good'] else 0<=r['page']<=255) and
          (r['reads']<=1 or r['page']==0) and (r['good']==5 or r['id']<1<<(8*max(0,r['good']-1))) and
          r['bus_writes']>=3*sum(q['issued'] for q in parts)+2*r['reads'] and
          (r['code'] or (have and r['good']==5 and not r['page'])) and
          bool(r['known'])==(not r['code'] and r['good']==5 and r['id'] in (0x01080000,0x01080001)),
          'inconsistent read-only Tavil ID')
    return dict(pin=pin,addresses=parts,addresses_resolved=have,result=TV_CODES[r['code']],codec_writes=0,**r)

def parse(t,level):
    begin=list(BEGIN.finditer(t));end=list(END.finditer(t));power=list(POWER.finditer(t))
    rows=list(REPLY.finditer(t));stats=list(STATUS.finditer(t))
    check(level in (1,2,3,4,5,6,7,8,9) and len(begin)==1 and int(begin[0][1])==level and int(begin[0][2])==769,
          'not the requested service')
    check(len(end)<=1 and len(power)<=1 and len(stats)<=1 and
          1+len(rows)+len(end)+len(power)==t.count('P1slim:') and len(stats)==t.count('P1ngd:'),'incomplete SLIMbus logs')
    check('P1cap:' not in t or (level>=4 and power and power[0][1]=='1'),'unexpected capability probe')
    check('P1tavil:' not in t or (level>=5 and power and power[0][1]=='1'),'unexpected Tavil probe')
    check(not end or end[0][3]=='0' or (level>=5 and 'P1tavil:' in t),'unexplained codec access')
    check(('P1reset:' not in t and 'P1rail:' not in t) or
          (level>=7 and power and power[0][1]=='1'),'unexpected reset procedure')
    check('P1wcd:' not in t or (level in (8,9) and 'P1reset:' in t and 'P1tavil: done' in t),'unexpected WCD access')
    check(level==9 or not ('P1amic:' in t or 'P1pcm:' in t),'unexpected microphone path')
    notices=list(re.finditer(r'^P1ngdirq: bits=(\d+) reconfig=(\d+) change=(\d+) pending=(\d+) bad=(\d+) first=(\d+)$',t,re.M))
    check(t.count('P1ngdirq:')==len(notices)<=1 and (not notices or level==9),'unexpected NGD event summary')
    supply={}
    if notices:
        ir=dict(zip('bits reconfig change pending bad first'.split(),map(int,notices[0].groups()),strict=True))
        check(ir['bits']<1<<32 and not ir['bits']&0xffffff and ir['bad']<1<<32 and
              bool(ir['bits']&1<<24)==bool(ir['reconfig']) and bool(ir['bits']&1<<28)==bool(ir['change']) and
              ir['pending']<=ir['reconfig']+ir['change'] and ir['first']<=254 and
              (not end or notices[0].start()>end[0].end()),'invalid NGD event summary')
        supply['ngd_events']=ir
    if level>=6:
        import tavil_supply
        supply['supply']=tavil_supply.parse(t,begin[0].start())
    else:check('P1supply:' not in t,'unexpected power survey')
    ready=begin[0][3]=='1'
    if not ready:
        check(not (end or rows or power or stats),'conflicting service state')
        return dict(ready=False,selected=False,transactions=[],**supply)
    check(len(end)==1 and rows and begin[0].end()<rows[0].start() and rows[-1].end()<end[0].start(),
          'invalid service lifetime')
    transactions=[]
    for i,r in enumerate(rows):
        row=dict(zip(('message','transaction','send_rc','reply','result','error','service_lost','elapsed_us'),map(int,r.groups())))
        check(row['message']==(32 if i==0 else 33) and row['transaction']==i+1 and i<=2,'unexpected request')
        check((not row['send_rc'] or not row['reply']) and (row['reply'] or row['result']==row['error']==65535),
              'conflicting transport state')
        row['accepted']=bool(row['reply'] and not any(row[k] for k in ('send_rc','result','error','service_lost')))
        transactions.append(row)
    selected=transactions[0]['accepted']
    check(int(end[0][1])==selected and bool(power)==(level>1 and selected),'power sequence')
    out=dict(ready=True,selected=selected,close_send_rc=int(end[0][2]),transactions=transactions,
             controller_status=None,power_request_observed=False,**supply)
    if power:
        active,inspected,released=map(int,power[0].groups())
        check(rows[-1].end()<power[0].start()<end[0].start() and active==(len(rows)>1 and transactions[1]['accepted'])
              and released==(len(rows)==3 and transactions[2]['accepted']) and
              (not active or len(rows)==3 or not released),'inconsistent power report')
        out.update(power_request_observed=len(rows)>1,active_ack=bool(active),inactive_ack=bool(released))
        if level>=4 and active:
            check(not stats,'mixed controller modes')
            out['capability']=capability(t,rows[1].end(),(rows[2] if len(rows)>2 else power[0]).start(),inspected)
            out['exchange_verified']=bool(out['capability']['code']==0 and released and not out['close_send_rc'])
            if level>=5:
                proceed=out['capability']['laddr']
                if level>=7 and proceed:
                    import tavil_wake
                    out['reset']=tavil_wake.decode(t,rows[1].end(),CAP_PRE.search(t).start())
                    proceed=out['reset']['invoked']
                elif level>=7:check('P1rail:' not in t and 'P1reset:' not in t,'reset without logical address')
                if proceed:
                    out['tavil']=decode_tavil(t,rows[1].end(),CAP_PRE.search(t).start(),int(end[0][3]),level>=7)
                else:check('P1tavil:' not in t and end[0][3]=='0','codec access without verified bus and pin')
        else:check(not inspected or (stats and active and level==3),'unexpected register read')
        if stats:
            z=stats[0];valid,version,status,cfg,laddr=map(int,z.groups())
            check(active and level==3 and len(rows)>=2 and rows[1].end()<z.start() and
                  z.end()<(rows[2] if len(rows)>2 else power[0]).start() and laddr==((status>>1)&1) and
                  valid==inspected and version<65536 and max(status,cfg)<1<<32 and
                  (not valid or (version!=65535 and max(status,cfg)!=0xffffffff)),'invalid status evidence')
            out['controller_status']=dict(valid=bool(valid),version=version,status=status,cfg=cfg,
                                          logical_address_flag=bool(laddr),writes=0)
    else:check(len(rows)==1 and not stats,'unexpected requests')
    if level in (8,9):
        ident=out.get('tavil',{})
        if ident.get('known') and ident.get('id')==0x01080001:
            import tavil_capture
            out['wcd']=tavil_capture.decode(t,ident,out['reset'])
            out['codec_writes']=out['wcd']['transactions']['writes']
            out['clock_sequence_verified']=bool(out['wcd']['register_sequence_verified'] and out['exchange_verified'])
            if level==9:
                import tavil_tx
                out['handset']=tavil_tx.decode(t,out['clock_sequence_verified'])
                out['codec_writes']+=out['handset'].get('transactions',{}).get('writes',0)
        else:check(all(k not in t for k in ('P1wcd:','P1amic:','P1pcm:')),'unverified codec programming')
    return out

def report(n):
    e=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    run=PRIVATE/'runs'/e['run'];trial=P/f'out/validated/ios-{n}'
    x=unpack_xnup((run/'ios.xnup').read_bytes());args=x['cmdline'].rstrip(b'\0').split()
    level=int((run/'slim-probe').read_text());flags=(trial/'trial-args').read_text().splitlines()
    check(level in (1,2,3,4,5,6,7,8,9) and flags.count(('--slim-select','--slim-power','--slim-status','--slim-capability','--tavil-id','--tavil-supply','--tavil-wake','--tavil-clocks','--tavil-capture')[level-1])==1 and
          all(args.count(k)==1 for k in (b'adsp=1',b'modem=0',b'ipa_preboot=2',b'ufs_write=0',b'p1_rmtfs=1',
                                        ('p1_slim=%d'%level).encode())) and
          len(args)==len({k.split(b'=')[0] for k in args}) and
          not any(k.startswith((b'mic=',b'p1_bus=',b'var_hfs=',b'loader_return_after=')) for k in args),
          'unexpected trial profile')
    check(e['manual_return_verified'] and e['returned_store']['installed_slot_verified'] and
          e['installed_source']['data']=='ram' and not e['kernel_panic_in_received_log'] and
          e['complete_final_log'] and e['audio']['shutdown'] and e['audio']['apr_ready'],'unverified return or DSP lifecycle')
    for entry,key in (('kernel','kernel.macho'),('ramdisk','root-audio.apfs')):
        check(x[entry]==(trial/key).read_bytes() and hashlib.sha256(x[entry]).hexdigest()==
              e['kernel_sha256' if entry=='kernel' else 'root_sha256'],'archived input mismatch')
    doc=board.gather()
    if level>1:board.check_ngd()
    if level>=4:
        import ngd_inputs
        ngd_inputs.check_protocol()
        check(b'P1cap: done code=' in x['kernel'],'wrong capability kernel')
    if level>=5:
        import tavil_bus
        tavil_bus.verify()
        check(b'P1tavil: done code=' in x['kernel'],'wrong Tavil kernel')
    if level>=6:
        import tavil_supply
        tavil_supply.verify()
        check(b'P1supply: rail=' in x['kernel'],'wrong power survey kernel')
    if level>=7:
        import tavil_wake
        tavil_wake.verify()
        shared=tavil_wake.camera_profile([a.decode('ascii') for a in args])
        check(b'P1reset: code=' in x['kernel'] and (not shared or b'P1share: window=' in x['kernel']),
              'wrong reset kernel for camera profile')
    if level in (8,9):
        import tavil_capture
        tavil_capture.verify()
        tavil_capture.isolated([v.decode('ascii') for v in args])
        check(not shared and b'P1wcd: end' in x['kernel'],'unverified WCD kernel')
    if level==9:
        import tavil_tx
        tavil_tx.verify()
        check(all(v in x['kernel'] for v in (b'P1amic: end',b'P1pcm: progress',b'P1pcm: end',b'P1amic: chan')),
              'no handset microphone capture implementation')
    files=link.reads(PRIVATE/'observations'/str(n)/'log',run)
    t,c=link.continuous(files)
    seen=tavil.advertisement(t,doc['audio']['service'])
    check(seen['apr_up'] and t.index('adsp: THE AUDIO DSP IS UP AND LINKED')<t.index('P1slim: begin'),'APR not up')
    record=dict(trial=n,run=e['run'],level=level,kernel_sha256=e['kernel_sha256'],root_sha256=e['root_sha256'],
        board_manifest=board.MANIFEST,coverage=c,advertisement=seen,**parse(t,level),
        orderly_shutdown=True,codec_identity_read=False,microphone_audio_verified=False,
        limits=['A successful close reports delivery to GLINK. QRTR DEL_CLIENT has no separate response.',
                'A power acknowledgement alone does not identify a codec or show microphone activity.'])
    if level==9:
        check((b'P1ngdirq: bits=' in x['kernel'])==('ngd_events' in record),'missing NGD event evidence')
        if record.get('handset',{}).get('pcm_transport_verified'):
            check(not record.get('ngd_events',{}).get('bad'),'unaccounted controller errors')
    if level>=7 and b'P1share: window=' in x['kernel']:
        record['power_window']=tavil_wake.share_window(t,shared)
    if 'tavil' in record:
        record['codec_identity_read']=bool(record['tavil']['good']==5)
        record['codec_identity_verified']=bool(record['exchange_verified'] and record['tavil']['known'] and
            (level<7 or record['reset']['rollback_verified'] and not record['reset']['code']))
    write_json(ROOT/f'evidence/p1/slim-{n}.json',record)
    print('trial',n,'mode',level,record['transactions'],record.get('capability') or record.get('controller_status'))
if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('trial',type=int)
    report(ap.parse_args().trial)
