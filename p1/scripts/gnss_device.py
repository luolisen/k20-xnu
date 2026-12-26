"""Recover a single, non-repeated QMI LOC and ambient light timeline.
Keep only protocol counters, state and hardware corroboration. Never export
positions, sentences, raw session data or the user's identifiers.
"""
import argparse,hashlib,json,os,re
from snapshot import ROOT,PRIVATE,check
from store_recovery import write_json
from pack_ram import P,unpack_xnup
from field_link import reads
from ios_images import digest
import slpi_device,dual_dsp_device,bootline,gnss_inputs

def separate_console(text,terminal):
    """A kernel line may split a launchd prefix on the byte console.
    Require an intact independent copy in the kernel ring. Never invent values.
    """
    _,sep,kmsg=terminal.partition('\n--- kernel message buffer ---\n')
    proof=[]
    def restore(m):
        row=m['row']
        assert m['head']+m['tail']=='com.apple.xpc.launchd|'
        check(sep and len(re.findall(r'^\[ *\d+\.\d+\]: '+re.escape(row)+r'$',kmsg,re.M))==1 and
              terminal.partition('\n--- kernel message buffer ---\n')[0].count(m[0])==1,'unconfirmed launchd interleave')
        proof.append(dict(offset=len(m['head']),tag=row.partition(':')[0],
                          sha256=hashlib.sha256(m[0].encode()).hexdigest()))
        return row+'\n'+m['head']+m['tail']
    pattern=(r'^(?P<head>com\.apple\.xpc\.launc)(?P<row>P1(?:loc|erm): [a-z0-9_]+=-?\d+'
             r'(?: [a-z0-9_]+=-?\d+)*)\n(?P<tail>hd\|)')
    text=re.sub(pattern,restore,text,flags=re.M)
    # A second, intact CREATE INDEX statement in the same boot can prove
    # the boundary of an embedded sampling checkpoint after early kmsg
    # records have aged out. Require both neighbouring sampled epochs.
    # Never reconstruct, drop, or fill in any field of the GNSS row.
    prefix=(r"CoreData: annotation:   Execute create index statement: NSSQLiteStatement "
            r"<0x[0-9a-f]+> on entity '\(null\)' with sql text 'CREATE INDEX IF NOT EXISTS ")
    checkpoint=(r'P1loc: epoch=(?P<epoch>[0-9]+) good=[01] bad=[0-9]+ gsv=[0-9]+ '
                r'view=[0-9]+ cn=[0-9]+ gga=[0-9]+ qualified=[0-9]+ used=[0-9]+')
    def split_index(m):
        other=m['left']+m['right']
        check(re.fullmatch(r'(?P<tab>Z[A-Z0-9]+)_(?P<col>Z[A-Z0-9]+)_INDEX ON '
              r"(?P=tab) \((?P=col)\)'",other) and
              re.search('^'+prefix+re.escape(other)+'$',text,re.M),'unconfirmed index interleave')
        epoch=int(m['epoch'])
        check(epoch>20 and not epoch%20 and text.count('P1loc: epoch=%d '%epoch)==1 and
              re.search('^P1loc: epoch=%d '%(epoch-20),text[:m.start()],re.M) and
              re.search('^P1loc: epoch=%d '%(epoch+20),text[m.end():],re.M),'unconfirmed epoch neighbours')
        proof.append(dict(tag='P1loc',epoch=epoch,source='same_boot_index_and_adjacent_epochs',
                     independent_kmsg=False,sha256=hashlib.sha256(m[0].encode()).hexdigest()))
        return m['head']+m['right']+'\n'+m['row']
    embedded=('^(?P<head>'+prefix+r'(?P<left>[A-Z0-9_]+?))(?P<row>'+checkpoint+
              r")\n(?P<right>[A-Z0-9_ ()]+')$")
    return re.sub(embedded,split_index,text,flags=re.M),proof

def records(text,tag):
    events=[]
    for line in text.splitlines():
        if tag+': ' not in line:continue
        check(re.fullmatch(tag+r': [a-z0-9_]+=-?\d+(?: [a-z0-9_]+=-?\d+)*',line),'interrupted '+tag+' event')
        kv=line.split()[1:]
        fields={k:int(v) for k,v in (x.split('=') for x in kv)}
        check(len(kv)==len(fields),'duplicate fields')
        events.append(fields)
    return events

def one(rows,k,keys=None):
    found=[x for x in rows if k in x]
    check(len(found)==1,'missing or ambiguous '+k)
    if keys:check(list(found[0])==keys.split(),'unexpected '+k+' event')
    return found[0]

def native_haptics(text,terminal,count,usb,pcm):
    """Correlate a native request window with PCM onsets and kernel timestamps.
    A user-authored USB command or an unrelated startup pulse is never a match.
    """
    core=records(text,'P1core');act=records(text,'P1act')
    check(act[:1]==[dict(ready=1,wf=0,min_gap_ms=150)],'actuator registration')
    pulses=[x for x in act if 'pulse' in x]
    n=count-3*usb
    expected=list(range(1,min(n,24)+1))+list(range(100,n+1,100))
    check(n>=0 and [x['pulse'] for x in pulses]==expected and
        all(list(x)==['pulse','peak','frames','elapsed_us','status','fault'] and
            256<x['peak']<=32768 and 0<x['frames']<=pcm and not x['status']&8 and not x['fault']
            and 55000<=x['elapsed_us']<=80000 for x in pulses) and
        all(x['frames']<y['frames'] for x,y in zip(pulses,pulses[1:])),'unmatched native pulses')
    ok=core==[dict(capable=1,created=1,running=1,error=0),dict(pattern=1,player=1,started=1,error=0),
              dict(stop=1,events=2)]
    stamps=[];ids=[];delta=None;frames=None
    if ok:
        window=text.split('P1core: pattern=',1)[1].split('P1core: stop=',1)[0]
        ids=[x['pulse'] for x in records(window,'P1act') if 'pulse' in x]
        if len(ids)==2 and ids[1]==ids[0]+1 and 'P1buzz: group=' not in window:
            pair=[x for x in pulses if x['pulse'] in ids]
            frames=pair[1]['frames']-pair[0]['frames']
            ring=terminal.partition('\n--- kernel message buffer ---\n')[2]
            for x in pair:
                row='P1act: '+' '.join(f'{k}={v}' for k,v in x.items())
                matches=re.findall(r'^\[ *(\d+)\.(\d{6})\]: '+re.escape(row)+r'$',ring,re.M)
                check(len(matches)<=1,'duplicate actuator timestamp')
                if matches:stamps.append(int(matches[0][0])*1000000+int(matches[0][1]))
            if len(stamps)==2:delta=stamps[1]-stamps[0]
    match=delta is not None and 1400000<=delta<=1600000 and frames>0
    return dict(core_haptics=core,actuator=act,native_request_completed=ok,pcm_pulses=n,
        pattern_pulse_numbers=ids,pattern_interval_us=delta,pattern_interval_frames=frames,
        pattern_matched=match,physical_feel_verified=False)

def loc(text,mode):
    rows=records(text,'P1loc')
    check(rows and rows[0]==dict(selected=mode,low_power_only=1,nv_ram=1),'wrong modem profile')
    peer=one(rows,'peer','peer port version instance')
    check(peer['version']==2 and not peer['instance'] and peer['port'] and
          'wifi: qrtr: a service: 16 (0x10), version 2, instance 0, at node %d port %d'%(peer['peer'],peer['port']) in text,
          'no matching on-wire LOC service')
    end=one(rows,'done','done registered started stopped cleared reports lists best signal tracked fixes errors ignored')
    check(end==rows[-1] and all(0<=end[x]<=1 for x in ('done','registered','started','stopped','cleared')) and
          0<=end['fixes']<=end['reports'] and 0<=end['tracked']<=end['best'] and 0<=end['signal']<=end['best'],
          'inconsistent terminal LOC counters')
    sent=[x for x in rows if 'sent' in x]
    idl=any('searched' in x for x in rows)
    sizes={33:18,34:39 if idl else 32,35:11,56:25,74:14,59:7,75:7,136:18,54:7,55:7,191:7}
    allowed=([33,34,35,33] if mode==1 else
             [33,59,74,75,56,34,35,33] if any('epochs' in x for x in rows) else [33,74,56,34,35,33])
    configured=any('subscription' in x for x in rows)
    if configured:
        state=one(rows,'subscription','subscription released')
        check(state['subscription']==1 and state['released'] in (0,1),'invalid measurement subscription')
        allowed=[33,59,74,75,56,136,34,35,136,33]
    periodic=any('periodic' in x for x in rows)
    if periodic:
        cycle=one(rows,'periodic','periodic timeouts continued restarts')
        resumes=[x['restart'] for x in rows if 'restart' in x]
        check(configured and cycle['periodic']==1 and 0<=cycle['restarts']<=2 and
              resumes==list(range(1,cycle['restarts']+1)) and
              0<=cycle['continued']+len(resumes)<=cycle['timeouts'],'invalid periodic session')
        allowed=allowed[:7]+[35,34]*len(resumes)+allowed[7:]
    orbit=any('origin' in x for x in rows)
    if orbit:
        check(periodic,'orbit query without measurement')
        allowed=allowed[:5]+[54,55,191]+allowed[5:]
    transfer=None
    if any('xtra_plan' in x for x in rows):
        check(orbit,'transfer before orbit query')
        plan=one(rows,'xtra_plan','xtra_plan source needed bytes parts fits')
        total=plan['bytes'];parts=plan['parts']
        check(0<=total<=131072 and parts==(total+1023)//1024 and
              all(plan[k] in (0,1) for k in ('xtra_plan','source','needed','fits')) and
              (not plan['xtra_plan'] or (total>=1024 and plan['source']==plan['needed']==plan['fits']==1)),
              'invalid XTRA transfer plan')
        delivered=one(rows,'xtra_completed','xtra_completed bytes_planned')
        acknowledgements=[x for x in rows if 'xtra_part' in x]
        commands=[x for x in sent if x['sent']==167]
        after=[x for x in rows if 'xtra_validity' in x]
        check(len(commands)<=parts and len(acknowledgements)<=len(commands) and
              delivered['bytes_planned']==(total if plan['xtra_plan'] else 0) and
              delivered['xtra_completed']==sum(not x['status'] for x in acknowledgements) and
              all(x['xtra_part']==i and x['echoed'] in (0,i) and 0<=x['mask']<2**64
                  for i,x in enumerate(acknowledgements,1)) and
              all(x['bytes']==29+min(1024,total-1024*i) for i,x in enumerate(commands)) and
              len(after)<=1 and (plan['xtra_plan'] or not (commands or after)),'inconsistent XTRA transfer')
        allowed=allowed[:8]+[167]*len(commands)+[55]*len(after)+allowed[8:]
        applied=bool(after and not after[0]['xtra_validity'] and after[0]['hours']>0 and
                     after[0]['current']==after[0]['start_present']==1)
        transfer=dict(plan=plan,part_count=len(commands),part_replies=len(acknowledgements),
            echoes=sum(x['echoed']==x['xtra_part'] for x in acknowledgements),
            final_constellation_mask=acknowledgements[-1]['mask'] if acknowledgements else None,
            completed=delivered['xtra_completed'],post_query=after[0] if after else None,
            accepted_and_current=bool(plan['xtra_plan'] and delivered['xtra_completed']==parts and applied))
    options=None
    if any(x['sent']==31 for x in sent):
        import loc_reference
        check(orbit and transfer is not None and configured,'unexpected START capability query')
        at=allowed.index(34)
        allowed.insert(at,31);sizes[31]=12
        option=one(rows,'start_options','start_options request_bytes mask m1')
        response=[x for x in rows if x.get('reply')==31]
        check(len(response)==1 and option['start_options']==1 and 0<=option['request_bytes']<=32 and
              0<=option['mask']<1<<(8*min(2,option['request_bytes'])),'invalid START field map')
        response=response[0]
        supported=not (response['error'] or response['result']) and bool(option['mask']&0x400)
        check(option['m1']==int(supported) and
              rows.index(sent[at])<rows.index(response)<rows.index(option)<rows.index(sent[at+1]),
              'power option not advertised before use')
        sizes[34]=50 if supported else 39
        starts=[x for x in rows if x.get('reply')==34]
        options=dict(**option,query_result=response['result'],query_error=response['error'],
            source=loc_reference.verify_m1(),advertised=supported,requested=supported,
            request_accepted=bool(supported and starts and all(not(x['error'] or x['result']) for x in starts)),
            rf_duty_cycle_measured=False)
    inventory=criteria=power=None
    bands=any('bands' in r for r in rows)
    if bands:
        policy=one(rows,'bands','bands lpm_read max_channels')
        check(policy==dict(bands=1,lpm_read=0,max_channels=16) and not any(x['sent']==65 for x in sent),
              'invalid signal statistics mode')
    if any(x['sent']==30 for x in sent) or any('map_bytes' in r for r in rows):
        check(options is not None,'message inventory without a supported-fields transaction')
        at=allowed.index(34);allowed.insert(at,30);sizes[30]=7
        words=one(rows,'map_bytes','map_bytes word0 word1 word2 criteria power')
        status=[x for x in rows if x.get('reply')==30]
        check(len(status)==1 and at+1<len(sent) and
              rows.index(option)<rows.index(sent[at])<rows.index(status[0])<rows.index(words)<rows.index(sent[at+1])
              and 0<=words['map_bytes']<=8192 and
              all(0<=words['word'+str(i)]<1<<(8*max(0,min(4,words['map_bytes']-4*i))) for i in range(3)),
              'invalid supported message inventory')
        ok=not (status[0]['result'] or status[0]['error'])
        for flag,msg in [('criteria',51),('power',65)]:
            check(words[flag]==int(ok and bool(words['word'+str(msg//32)]&(1<<(msg%32))))
                  and (0 if msg==65 and bands else words[flag])==sum(x['sent']==msg for x in sent),
                  'unsupported or missing '+flag+' read')
        inventory=dict(**words,reply=status[0],source=loc_reference.verify_inventory())
        if bands:
            check(rows.index(words)<rows.index(policy)<rows.index(sent[at+1]),'unexpected channel policy placement')
            inventory['measurement_policy']=policy
    if any(x['sent']==51 for x in sent) or any('criteria_status' in r for r in rows):
        check(inventory and inventory['criteria'],'unsolicited fix criteria')
        at=allowed.index(34)+1;allowed.insert(at,51);sizes[51]=7
        line=one(rows,'criteria_status','criteria_status fields accuracy intermediate interval timeout_ms power between')
        status=[x for x in rows if x.get('configured')==51]
        check(len(status)==1 and at+1<len(sent) and
              rows.index(sent[at-1])<rows.index(sent[at])<rows.index(status[0])<rows.index(line)<rows.index(sent[at+1])
              and any(x.get('report')==1 for x in rows[:rows.index(sent[at])]) and
              line['criteria_status']==status[0]['status'] and 0<=line['criteria_status']<0x20000 and
              0<=line['fields'] and not line['fields']&~327 and
              all(0<=line[k]<2**32 and (line['fields']&bit or not line[k]) for k,bit in
                  zip(('accuracy','intermediate','interval','timeout_ms','power','between'),(1,2,4,64,256,256),strict=True)),
              'invalid fix criteria')
        criteria=dict(**line,high_one_second_confirmed=not line['criteria_status'] and
            (line['fields']&7)==7 and (line['accuracy'],line['intermediate'],line['interval'])==(3,1,1000))
    if any(x['sent']==65 for x in sent) or any('power_status' in r for r in rows):
        check(options is not None,'power read without START field inventory')
        at=allowed.index(34)+(1+int(bool(criteria)) if inventory else 0)
        if inventory:check(inventory['power'] and at<len(sent) and
              any(x.get('report')==1 for x in rows[:rows.index(sent[at])]),'premature receiver power query')
        allowed.insert(at,65);sizes[65]=7
        raw=one(rows,'power_status','power_status present lpm')
        status=[x for x in rows if x.get('configured')==65]
        check(len(status)==1 and status[0]['status']==raw['power_status'] and
              0<=raw['power_status']<0x20000 and 0<=raw['lpm']<=raw['present']<=1 and
              at+1<len(sent) and rows.index(option)<rows.index(sent[at])<rows.index(status[0])
              <rows.index(raw)<rows.index(sent[at+1]),'invalid GNSS power inventory')
        power=dict(**raw,source=loc_reference.verify_lpm(),
                   qmi_error=raw['power_status']-65536 if raw['power_status']>=65536 else None,
                   enabled=bool(raw['lpm']) if not raw['power_status'] and raw['present'] else None,
                   operating_mode_changed=False,rf_duty_cycle_measured=False)
    issued=[x['sent'] for x in sent]
    check(all(x==dict(sent=x['sent'],tx=i,bytes=x['bytes'] if transfer and x['sent']==167 else sizes.get(x['sent']),mode=1) for i,x in enumerate(sent,1)) and
          (issued==allowed or (issued[-1:]==[33] and issued[:-1]==allowed[:len(issued)-1]) or
           (configured and issued in ([33,59,74,75,56,136,34,35,33],[33,59,74,75,56,136,136,33]))),
          'unrecognized LOC transaction sequence')
    replies=[x for x in rows if 'reply' in x or 'configured' in x]
    check(all(x['mode']==1 for x in replies),'unexpected modem state')
    ack=[x.get('reply',x.get('configured')) for x in replies]
    clean=issued==allowed and ack==issued and all(not x.get('status',0) and not x.get('result',0) and
          not x.get('error',0) for x in replies) and all(end[x] for x in ('done','registered','started','stopped','cleared')) and not end['errors']
    reports=[x for x in rows if 'report' in x]
    lists=[x for x in rows if 'list' in x]
    for rs,k,maximum in [(reports,'report',end['reports']),(lists,'list',end['lists'])]:
        check(not maximum or rs and rs[0][k]==1 and rs[-1][k]<=maximum,'missing first '+k)
        check(all(y[k]>x[k] for x,y in zip(rs,rs[1:])),'repeated '+k)
    check(all(0<=x['fixes']<=end['fixes'] for x in reports) and
          all(0<=x['signal']<=x['visible']<=end['best'] and x['tracking']<=x['visible'] for x in lists),
          'inconsistent sample counters')
    first=next((x for x in reports if x['fixes']>0),None)
    if end['fixes']:
        check(first and first['status']==0 and first['tech']&1 and not first['tech']&48 and
              first['used'] and first['timed']==first['coords']==1 and 0x800000<=first['acc_bits']<0x7f800000,
              'missing qualified GNSS sample')
    result=dict(peer=peer,commands=issued,acknowledgements=ack,engine_on=any(x.get('engine')==1 for x in rows),
        transport_clean=bool(clean),terminal=end,reported_status=sorted({x['status'] for x in reports}),
        sampled_technologies=sorted({x['tech'] for x in reports}),observed_timeout=any(x['status']==3 for x in reports),
        first_qualified_report=first['report'] if first else None,fix_observed=bool(end['fixes']),
        ios_location_verified=False,coordinates_exported=False,raw_nmea_exported=False,
        rejected_headers=[dict(message=x['rejected'],length=x['size']) for x in rows if 'rejected' in x])
    if options:result['start_options']=options
    if power:result['receiver_power']=power
    if inventory:result['supported_messages']=inventory
    if criteria:result['fix_criteria']=criteria
    if idl:
        result['satellite_status']=one(rows,'searched','searched extended_sv expanded_nmea high_accuracy')
        result['satellite_status']['tracked']=end['tracked']
        check(result['satellite_status']['searched']<=end['best'] and
              all(x['tracking']+x['searching']<=x['visible'] for x in lists),'inconsistent search counts')
    else:
        # Earlier kernels compared the IDL status to 2. Keep the original
        # terminal counter for traceability but explicitly correct its meaning.
        result['satellite_status']=dict(searched=end['tracked'],tracked=None,
            legacy_counter='terminal.tracked counted SEARCH, not TRACK (Qualcomm LOC v02)')
    if configured:
        result['measurement_subscription']=state
        check(not clean or state['released']==1,'measurement reporting left active')
    if periodic:
        result['periodic']=cycle
        sky=one(rows,'eph','eph alm sv_systems track_systems track_lists signal_lists')
        check(0<=max(sky['alm'],sky['eph'])<=end['best'] and
              0<=max(sky['signal_lists'],sky['track_lists'])<=end['lists'] and
              bool(sky['signal_lists'])==bool(end['signal']) and bool(sky['track_lists'])==bool(end['tracked']) and
              not sky['track_systems']&~sky['sv_systems'],'inconsistent sky data')
        result['orbital_data']=sky
    if orbit:
        origin=one(rows,'origin','origin limit chunk servers https provider format')
        validity=one(rows,'validity','validity start_present hours current')
        control=one(rows,'control','control known enabled unsupported disabled other')
        for msg,row,field in [(54,origin,'origin'),(55,validity,'validity'),(191,control,'control')]:
            extra=[after[0]['xtra_validity']] if msg==55 and transfer and after else []
            check([r['status'] for r in replies if r.get('configured')==msg]==[row[field]]+extra,'inconsistent query status')
        check(0<=origin['servers']<=3 and 0<=origin['https']<1<<origin['servers'] and
              all(0<=origin[k]<1<<(4*origin['servers']) for k in ('provider','format')) and
              validity['current'] in (0,1) and (not validity['current'] or
              (not validity['validity'] and validity['hours']>0 and validity['start_present']==1)),
              'invalid orbit data source')
        fields=[control[k] for k in ('enabled','unsupported','disabled','other')]
        check(control['known']<64 and sum(fields)==control['known'] and
              all(x>=0 and not x&~control['known'] and not any(x&y for y in fields[i+1:])
                  for i,x in enumerate(fields)),'invalid constellation control')
        result['assistance']=dict(source=origin,validity=validity,constellations=control,
            control_bit_order=['gps','glonass','beidou','qzss','galileo','navic'],
            measurement_bit_order=['gps','galileo','sbas','compass_deprecated','glonass','beidou','qzss','navic'],
            attempted_download=False,attempted_transfer=False)
        if any('vendor_hosts' in x for x in rows):
            import loc_vendor
            match=one(rows,'vendor_hosts','vendor_hosts vendor_urls')
            hosts,urls=match.values()
            check(not hosts&~origin['https'] and not urls&~hosts,'incompatible vendor origin flags')
            resolved=[]
            for i in range(origin['servers']):
                host=(origin['provider']>>(4*i))&15;fmt=(origin['format']>>(4*i))&15
                check(bool(urls&(1<<i))==(host in (9,10,11) and fmt in loc_vendor.MODEM_FORMATS),'vendor identity')
                if urls&(1<<i):
                    resolved.append(dict(slot=i,server_number=host-8,format=fmt,file=loc_vendor.MODEM_FORMATS[fmt]))
            result['assistance'].update(**match,verified_client_matches=resolved)
        if transfer:
            check([x['status'] for x in acknowledgements]==[x['status'] for x in replies if x.get('configured')==167],
                  'orbit statuses disagree')
            if plan['source']:
                check(sorted(x['server_number'] for x in resolved if x['format']==8)==[1,2,3],
                      'wrong source for predicted orbits')
            result['assistance'].update(attempted_transfer=bool(commands),host_supplied=True,transfer=transfer)
    if any('measured' in x for x in rows):
        summary=one(rows,'measured','measured entries tracked fresh nonzero peak10 clock metrics systems barred')
        series=[x for x in rows if 'meas' in x]
        check(bool(series)==bool(summary['measured']) and
              all(a['meas']<b['meas'] for a,b in zip(series,series[1:])) and
              all(0<=x['meas']<=summary['measured'] and all(0<=x[k]<=summary[k] for k in x if k!='meas')
                  for x in series) and
              0<=summary['barred']<=summary['entries']<=(24 if periodic else 16)*summary['measured'] and
              max(summary[k] for k in ('tracked','fresh','nonzero'))<=summary['entries']-summary['barred'] and
              max(summary['clock'],summary['metrics'])<=summary['measured'],'LOC measurement count mismatch')
        result['measurement_summary']=summary
        result['measurement_checkpoints']=series
        if periodic:
            systems=[x for x in rows if 'system' in x]
            check([x['system'] for x in systems]==[i+1 for i in range(8) if summary['systems']&(1<<i)] and
                  all(x['agc_lo']<=x['agc_hi'] and x['bp_lo']<=x['bp_hi'] and
                      all(0<=x[k]<=x['entries'] for k in ('fresh','code','edge','ms')) and
                      x['peak10']<=summary['peak10'] for x in systems) and
                  all(sum(x[k] for x in systems)<=summary[j] for k,j in
                      [('entries','entries'),('count','metrics'),('fresh','fresh')]),'LOC system totals')
            result['measurement_systems']=systems
            if any('rf_system' in x for x in rows):
                valid=[x for x in rows if 'rf_system' in x]
                check([x['rf_system'] for x in valid]==[x['system'] for x in systems],'missing RF validity')
                for s,v in zip(systems,valid,strict=True):
                    for key in ('agc','bp'):
                        count=v[key+'_valid'];lo=s[key+'_lo'];hi=s[key+'_hi']
                        check(0<=count<=s['count'] and -2**31<=lo<=hi<0x7fffffff and
                              (count or lo==hi==0),'invalid RF range')
                        s[key+'_valid']=count
                        s[key+'_missing']=s['count']-count
                    s['hal_agc_db_range']=[-s['bp_hi']/100,-s['bp_lo']/100] if v['bp_valid'] else None
    if periodic and 'measurement_systems' in result:
        import gnss_quality
        result['reception']=gnss_quality.reception(sky,lists,end,summary,systems,series)
        if any('channels' in r for r in rows):
            result['signal_channels']=gnss_quality.channels(rows,summary,systems)
    check(not bands or (inventory and 'signal_channels' in result),'missing signal channel summary')
    if mode==2:
        a=one(rows,'standalone','standalone rtc omitted nmea gsv view')
        check(a['omitted']<=end['lists'] and a['gsv']<=a['nmea'],'inconsistent NMEA')
        result['standalone']=a
    if any('epochs' in x for x in rows):
        result['epochs']=one(rows,'epochs','epochs bad gga qualified used cn cn_fields sv_flags')
        result['queries']=[dict(command=x['query'],ok=x['ok'],value=x['value']) for x in rows if 'query' in x]
        if clean and mode==2:check([(q['command'],q['ok'],q['value']) for q in result['queries']] in (
            [(59,1,1),(75,1,4)],[(59,1,3),(75,1,4)]),'standalone readback mismatch')
    return result

def light(text):
    rows=records(text,'P1light')
    if not rows:return None
    begin=one(rows,'begin','begin cb bks notify')
    check(begin==dict(begin=1,cb=1,bks=1,notify=1) and one(rows,'stream')==dict(stream=1),'ambient startup')
    samples=[x for x in rows if 'seq' in x]
    writes=[x for x in rows if 'write' in x]
    verifies=[x for x in rows if 'verify' in x]
    check(samples and all(y['seq']>=x['seq'] for x,y in zip(samples,samples[1:])),'light order')
    ok=[x for x in samples if x['quality']>=2 and x['proxq']>=2 and x['heartbeat']==1 and x['lux10']>=0]
    check(ok and all(not x['near'] and x['on']==1 and (x['auto']==1 or x.get('local')==1)
          for x in samples if x['ready']),'ungated brightness')
    check([x['write'] for x in writes]==list(range(1,len(writes)+1)) and len(verifies)<=len(writes) and
          all(1<=x['to']<=100 and 0<abs(x['to']-x['from'])<=5 for x in writes),'invalid ramp')
    matched=0
    for i,(x,y) in enumerate(zip(writes,verifies),1):
        check((i,x['from'],x['to'])==(y['verify'],y['prior'],y['requested']),'readback pair')
        good=y.get('feedback')==1 and (y['panel']-x['from'])*(x['to']-x['from'])>0 and (
            abs(y['panel']-x['to'])<=2 and abs(y['slider']-x['to']*10)<=20)
        if good:matched+=1
        check(y['matched']==matched and y['blocked']==int(not good),'readback mismatch')
    last=[x for x in rows if 'end' in x]
    if last:check(len(last)==1 and last[0]['requests']==len(writes) and last[0]['matched']==matched,'light stop')
    return dict(high_quality_checkpoints=len(ok),lux_tenths_range=[min(x['lux10'] for x in ok),max(x['lux10'] for x in ok)],
        proximity_states=sorted({x['near'] for x in ok}),auto_preferences=sorted({x['auto'] for x in ok}),
        native_capabilities=[x for x in rows if 'arm' in x],local_trial_seen=any(x.get('local')==1 for x in ok),
        panel_percents=sorted({x['panel'] for x in ok if x['panel']>=0}),requests=writes,readbacks=verifies,
        matched=matched,changed_and_confirmed=bool(writes and matched==len(writes)),shutdown=last or None,
        user_switch_tested=False,installed=False)

def report(n):
    check(196<=n<=999,'trial')
    meta=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    d=PRIVATE/'runs'/meta['run'];v=P/f'out/validated/ios-{n}'
    check(d.resolve()==d and re.fullmatch(r'\d{8}T\d{6}Z',d.name) and meta['installed_source']['data']=='ram' and
          meta['manual_return_verified'] and meta['returned_store']['installed_slot_verified'] and
          meta['returned_store']['desktop'] and meta['installed_source']['package']==meta['returned_store']['package'] and
          json.loads((d/'returned-store.json').read_bytes())==meta['returned_store'] and not meta['kernel_panic_in_received_log'],
          'unverified return')
    log=(d/'kernel.log').read_bytes(); boot=unpack_xnup((d/'ios.xnup').read_bytes())
    cmd=boot['cmdline'][:-1].decode('ascii');gnss_inputs.profile(cmd.split())
    mode=int(next(k.split('=')[1] for k in cmd.split() if k.startswith('p1_gnss=')))
    flag='--gnss-passive' if 'p1_meas=1' in cmd.split() and 'haptic=9' not in cmd.split() else '--gnss-core' if 'haptic=9' in cmd.split() else '--gnss-buzz' if 'haptic=8' in cmd.split() else '--gnss-feel' if 'haptic=7' in cmd.split() else '--gnss-imu' if 'haptic=6' in cmd.split() else '--gnss-hardware' if 'haptic=4' in cmd.split() else '--gnss-standalone' if mode==2 else '--gnss'
    orbits='p1_xtra=1' in cmd.split()
    m1='p1_m1=1' in cmd.split()
    check((d/'gnss-m1').is_file()==m1 and (not m1 or (d/'gnss-m1').read_bytes()==b'query-first\n'),
          'invalid START option marker')
    check((d/'orbit-file.json').is_file()==orbits and
          (v/'trial-args').read_text().splitlines()==['device','--installed',meta['installed_source']['package'],
        '--profile','panel','--rtc','--ipa','2','--adaptive','--slpi-service',flag]+(['--orbits'] if orbits else [])+
        (['--gnss-m1'] if m1 else []),'wrong archived command')
    for key,target,sha in [('kernel','kernel.macho','kernel_sha256'),('ramdisk','root-device.apfs','root_sha256')]:
        check(boot[key]==(v/target).read_bytes() and digest(v/target)==meta[sha],'archived inputs changed')
    files=reads(d,d)
    captures,excluded=slpi_device.continuous(files,log)
    raw,tail=dual_dsp_device.finish(captures,log)
    text=raw.decode('utf8','replace').replace('\r','')
    text,proof=separate_console(text,log.decode('utf8','replace').replace('\r',''))
    result=dict(trial=n,run=d.name,profile=flag,installed_source=meta['installed_source'],returned_store=meta['returned_store'],
         kernel_sha256=meta['kernel_sha256'],root_sha256=meta['root_sha256'],bootline=bootline.observed(cmd,log),
         coverage=dict(files=len(files),sha256=hashlib.sha256(raw).hexdigest(),terminal_sha256=hashlib.sha256(log).hexdigest(),
                       excluded=excluded,**tail),gnss=loc(text,mode),light=light(text))
    check(m1==('start_options' in result['gnss']),'missing or unexpected START capabilities')
    inventory=result['gnss'].get('supported_messages')
    check((m1 and b'P1loc: map_bytes=' in boot['kernel'])==bool(inventory),'unexpected message inventory')
    bands=b'P1loc: bands=' in boot['kernel']
    check((bands and m1)==bool(inventory and 'measurement_policy' in inventory) and
          (bands and bool(result['gnss'].get('measurement_systems')))==('signal_channels' in result['gnss']),
          'missing or extra signal channel diagnostics')
    power=bool(inventory['power'] and not bands) if inventory else m1 and b'P1loc: power_status=' in boot['kernel']
    check(power==('receiver_power' in result['gnss']),
          'missing or unexpected receiver power report')
    if flag=='--gnss-passive':
        import passive_loc
        result['passive']=passive_loc.observed(text)
        import gnss_quality
        result.update(gnss_quality.paired(text,result['gnss'],b'Raphael private RAM GNSS receiver' in boot['kernel']))
        quit_mode=next((int(x.split('=')[1]) for x in cmd.split() if x.startswith('p1_quit=')),0)
        result['shutdown']=gnss_quality.shutdown(text,log.decode('utf8','replace').replace('\r',''),quit_mode)
    if proof:result['coverage']['interleaving']=proof
    if orbits:
        import loc_xtra
        record=json.loads((d/'orbit-file.json').read_bytes())
        check(re.fullmatch('[0-9a-f]{64}',record['sha256']),'invalid orbit digest')
        data=(loc_xtra.OUT/(record['sha256']+'.ram')).read_bytes()
        loc_xtra.verify_blob(data,record)
        assist=result['gnss']['assistance']
        check(boot['ramdisk'].count(data)==1 and assist['transfer']['plan']['bytes']==record['bytes'],
              'orbit file absent from delivered APFS')
        assist.update(host_file_sha256=record['sha256'],host_mirrors=record['mirrors'],on_device_download=False)
    if mode==2:
        result['peripherals']=dict(erm_type_readback='raphael-haptic: type=0x15 subtype=0x9 writable=1' in text,
            torch_type_readback='torch: the module says type 0x18, subtype 0x4, revision 0:' in text,
            thermal_stage_zero=bool(re.search(r"torch: the PMIC's temperature alarm .*: stage 0 ",text)),
            pulse_sequence_completed='raphael-haptic: bounded 60ms test completed' in text,
            erm_worker_fault_free=bool(re.search(r'raphael-haptic: worker done events=\d+ capped=\d+ fault=0 ',text)),
            torch_service_ready="torch: THE LIGHT IS DARWIN'S (/dev/hakios-torch)" in text,
            physical_pulse_confirmed=False,light_output_confirmed=False)
        torch=records(text,'P1torch')
        if torch:
            result['peripherals']['torch_state_query']=torch==[dict(survey=1,spawn=0),dict(exited=1,status=0)]
        if flag in ('--gnss-buzz','--gnss-core'):
            pulses=records(text,'P1buzz')
            acknowledged=re.findall(r'^(\d\d:\d\d:\d\dZ) USB haptic request acknowledged, check P1buzz completion$',
                                (P/f'logs/phone-ios-{n}.log').read_text(),re.M)
            check(len(acknowledged)<=6,'too many host requests')
            seek=0
            for group in range(1,len(acknowledged)+1):
                check(pulses[seek:seek+1]==[dict(armed=1,next=group)],'haptic not armed')
                seek+=1
                for idx in range(1,4):
                    row=pulses[seek];seek+=1
                    check(row['group']==group and row['index']==idx and row['ok']==1 and not row['status']&8 and
                          55000<=row['elapsed_us']<=80000,'unverified host pulse')
                check(pulses[seek:seek+1]==[dict(complete=group,pulses=3,fault=0)],'haptic fault')
                seek+=1
            check(pulses[seek:] in ([],[dict(armed=1,next=len(acknowledged)+1)]) and pulses,'unexpected host commands')
            quiesce=re.findall(r'^raphael-haptic: quiesced events=(\d+) capped=(\d+) PCM=(\d+) fault=(\d+)$',text,re.M)
            check(len(quiesce)==1,'missing ERM shutdown')
            count,cap,pcm,fault=map(int,quiesce[0])
            check(not cap and not fault and count>=3*len(acknowledged) and
                  (flag=='--gnss-core' or (count==3*len(acknowledged) and pcm==0)),'unmatched pulses')
            result['peripherals'].update(erm_worker_fault_free=True,usb_requests=acknowledged,usb_events=pulses,
                pulse_sequence_completed=bool(acknowledged),total_events=count,pcm_frames=pcm)
            if n==202:
                witness=json.loads((ROOT/'evidence/p1/erm-feel-202.json').read_bytes())
                check(witness['run']==d.name and len(acknowledged)==2 and
                      [x['usb_ack_utc'].split('T')[1] for x in witness['observations']]==acknowledged and
                      witness['observations'][1]['held'] and witness['observations'][1]['pulses_felt']==3,'operator timing')
                result['peripherals'].update(physical_pulse_confirmed=True,human_feel_group=2)
            if flag=='--gnss-core':
                result['peripherals'].update(native_haptics(text,log.decode('utf8','replace').replace('\r',''),
                    count,len(acknowledged),pcm))
        if flag=='--gnss-feel':
            feel=records(text,'P1feel')
            check(feel[:1]==[dict(armed=1,delay_ms=1000,limit=1)] and (len(feel)==1 or
                  feel[1:]==[dict(released=1),dict(played=1,fault=0)] and
                  text.count('raphael-haptic: worker done events=1 capped=0 fault=0 PCM=0')==1 and
                  'buttons: volume up released at ' in text),'manual haptic sequence')
            result['peripherals']['manual_replay']=feel
        if flag=='--gnss-imu':
            import erm_device
            imu=erm_device.live(text)
            result['erm_imu']=imu
            result['peripherals'].update(pulse_sequence_completed=imu['complete'],
                physical_pulse_confirmed=imu['physical_response'])
    write_json(ROOT/f'evidence/p1/gnss-device-{n}.json',result)
    return result

if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('trial',type=int)
    r=report(ap.parse_args().trial)
    print(r['trial'],r['gnss']['terminal'],'transport clean',r['gnss']['transport_clean'],'panel writes verified',(r['light'] or {}).get('matched'))
