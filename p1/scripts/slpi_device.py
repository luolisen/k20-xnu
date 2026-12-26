"""Corroborate the sensor directory and image checks with the original USB snapshots and firmware."""
import argparse,json,os,re,struct,hashlib
from snapshot import PRIVATE,ROOT,check
from pack_ram import unpack_xnup,P
from ios_images import digest
from store_recovery import write_json
from camera_cycles import sequences,LIVE,HEAD,RING
from field_link import reads
import slpi_inputs as slpi
import bootline

IMAGE='ready disk bytes image segments payload zero pages'.split()
DIRECTORY='dir bytes free line entries in out descriptor tx rx writes'.split()

def link_result(text,image,directory,limit=200):
    """Keep partial startup evidence. A cleanup is never counted as a link."""
    grammar={
        'pas':'pas rc answer','memory':'memory verify file zero','ready':'state ready_us agreed',
        'polls':'polls peer broken','stage':'stage prepared started state linked hello in out services ssc_node ssc_port cancel',
        'stop':'stop live ack down aop_off rails_off thread_off','done':'done clean'}
    records={};order=[];calls=[];rails=[]
    def accept(key,row):
        check(key not in records,'duplicate '+key)
        records[key]=row;order.append(key)
    for line in text.splitlines():
        if 'P1sensor:' in line:
            for key,cols in grammar.items():
                prefix='P1sensor: '+('stop ' if key=='stop' else '')
                names=cols.split()[1:] if key=='stop' else cols.split()
                m=re.fullmatch(prefix+' '.join(k+r'=(-?\d+)' for k in names),line)
                if not m:continue
                row=dict(zip(names,map(int,m.groups()),strict=True))
                if key=='pas':
                    calls.append(row);key='pas'+str(row['pas'])
                else:check(min(row.values())>=0,'negative sensor counter')
                accept(key,row)
                break
            else:check(False,'unrecognized or interrupted SLPI startup event')
        elif 'P1island:' in line:
            m=re.fullmatch(r'P1island: xo=3 cx=(\d+)/(\d+)/(\d+) mx=(\d+)/(\d+)/(\d+)',line)
            if m:
                vals=list(map(int,m.groups()))
                for before,target,level in (vals[:3],vals[3:]):
                    check(0<=before<=target<=15 and level>=384 and (target==before or level==384),'bad supply plan')
                accept('plan',dict(xo=3,cx=vals[:3],mx=vals[3:]))
                continue
            m=re.fullmatch(r'P1island: on=([01]) ok=([01]) held=([01]) changed=([01])/([01])',line)
            check(m,'unrecognized or interrupted island event')
            row=dict(zip(('on','ok','held','cx','mx'),map(int,m.groups()),strict=True))
            rails.append(row);accept('power'+str(row['on']),row)
    check(all(k in records for k in ('polls','stage','stop','done')),'missing link termination')
    stages=['pas513','pas514','memory','plan','power1','pas517','ready','polls','stage','pas518','power0','stop','done']
    check([k for k in stages if k in records]==order,'unexpected DSP event order or PAS id')
    stats=records['stage'];stop=records['stop'];done=records['done'];polls=records['polls']
    stage=stats['stage']
    check(stage<=10 and stage==done['done'] and stats['prepared']==int(stage>=2) and
          stats['started']==stop['live']==int(stage>=6) and stats['linked']==int(stage>=9) and
          stats['cancel']<=1 and stats['services']<=64 and stats['hello']<=stats['in'] and
          polls['polls']<=limit and polls['broken']<=1 and all(x<=1 for x in stop.values()) and
          stop['ack']<=stop['live'],'inconsistent DSP stage')
    def passed(key):return key in records and records[key]['rc']==records[key]['answer']==0
    check(('pas514' in records)==passed('pas513') and
          ('pas513' not in records or stage>=2) and ('memory' not in records or passed('pas514')) and
          ('pas517' in records or stage<6) and ('pas517' not in records or stage>=5) and
          passed('pas517')==bool(stop['live']) and ('pas518' in records)==bool(stop['live']) and
          stop['down']==int(not stop['live'] or passed('pas518')),'unexpected PAS lifetime')
    if 'memory' in records:
        mem=records['memory']
        check(mem['file']==image['payload'] and mem['zero']==image['zero'] and
              mem['verify']<=mem['memory']<=1,'memory plan differs from input')
    if stage>=3:check(records.get('memory',{}).get('verify')==1,'no memory verification')
    check(directory==dict(dir=1,bytes=196608,free=196576,line=32,entries=0,
          **{'in':0,'out':0},descriptor=0,tx=0,rx=0,writes=0),'initial directory differs')
    if stage>=4:
        plan=records.get('plan');power=records.get('power1')
        check(plan and power and power['ok']==power['held']==1 and
              all(power[k]==int(plan[k][0]!=plan[k][1]) for k in ('cx','mx')),'no verified island vote')
    if 'power0' in records:
        off=records['power0']
        check('power1' in records and stop['down'] and stop['aop_off'] and
              stop['rails_off']==off['ok'] and (not off['ok'] or not (off['held'] or off['cx'] or off['mx'])),
              'inconsistent release')
    if 'power1' in records and stop['rails_off']:check('power0' in records,'missing island release')
    clean=all(stop[k] for k in ('down','aop_off','rails_off','thread_off'))
    if 'P1sdma:' in text:
        restored=re.findall(r'(?m)^P1sdma: stage=.* restore=([01]) retained=[01]$',text)
        check(len(restored)==1,'missing sensor translation release')
        clean=clean and restored==['1']
    check(done['clean']==int(clean),'inconsistent cleanup')
    ready=records.get('ready',{})
    check(bool(ready)==bool(stop['live']) and ready.get('agreed',0)<=1,'missing DSP status')
    if stage>=7:check(ready['agreed']==1 and ready['state']&11==2,'unexpected ready state')
    check(bool(stats['ssc_node'])==bool(stats['ssc_port']) and
          (not stats['ssc_port'] or stats['services']>0),'incoherent SSC address')
    if stage==10:
        check(stats['state']&11==2 and polls['polls']==limit and not stats['cancel'] and not polls['broken'] and
              polls['peer'] and stats['hello'] and stats['out'],'incomplete QRTR observation')
    if stats['ssc_port']:
        ep=(stats['ssc_node'],stats['ssc_port'])
        events=re.findall(r'(?m)^adsp: qrtr: a service: 400 \(0x190\), version (\d+), instance (\d+), at node (\d+) port (\d+)$',text)
        check(any(tuple(map(int,event[-2:]))==ep for event in events),'no matching on-wire SSC announcement')
    if stage==10:
        check(('adsp: qrtr: HELLO FROM NODE %d; ours to it: SENT'%polls['peer']) in text,'no independent QRTR handshake')
    return dict(firmware_launched=bool(stop['live']),pas=calls,memory=records.get('memory'),
        supply_plan=records.get('plan'),supply_events=rails,ready=ready,polls=polls,session=stats,
        shutdown=stop,resources_released=clean,qrtr_verified=stage==10,
        ssc_announced=bool(stats['ssc_port']),clean_link=bool(stage==10 and clean and stop['ack']))

def parse(text,blob,mode=1,*,unobserved=None):
    lines=[line for line in text.splitlines() if 'P1slpi:' in line]
    check(len(lines)==2 and text.count('P1slpi:')==2,'missing or interrupted SLPI records')
    def row(keys,line):
        m=re.fullmatch('P1slpi: '+' '.join(k+r'=(-?\d+)' for k in keys),line)
        check(m,'unrecognized sensor report')
        return dict(zip(keys,map(int,m.groups()),strict=True))
    image=row(IMAGE,lines[0]);directory=row(DIRECTORY,lines[1])
    n=struct.unpack_from('<H',blob,44)[0]
    entries=[struct.unpack_from('<8I',blob,52+i*32) for i in range(2,n)]
    payload=sum(s[4] for s in entries)
    zero=sum(s[5]-s[4] for s in entries)
    extent=max(s[3]+s[5] for s in entries)-min(s[3] for s in entries)
    expected=dict(ready=1,disk=1,bytes=len(blob),image=1,segments=len(entries),payload=payload,
                  zero=zero,pages=extent//4096)
    check(directory['writes']==0 and directory['dir'] in (0,1) and min(directory.values())>=0,'unexpected write or status')
    if image['image']:
        check(image==expected,'on-device firmware layout differs from original program headers')
    else:check(image['image']==0 and not directory['dir'],'directory checked despite image failure')
    if directory['dir']:
        size=directory['bytes'];entries=directory['entries'];line=directory['line']
        active=[directory[k] for k in ('in','out','descriptor','tx','rx') if directory[k]]
        check(32<=size<=0x200000-4096 and len(active)<=entries<=4096 and
              directory['free']+32+sum(active)+16*entries<=size and
              (not line or (line<=size and not line&(line-1))),'invalid SMEM bounds')
    else:check(not any(directory.values()),'partial sensor directory')
    result=dict(image=image,directory=directory,firmware_layout_verified=image==expected,
        directory_verified=bool(directory['dir']),firmware_launched=False,physical_sampling=False)
    limit=1800 if mode>=8 else 1400 if mode>=6 else 200
    if mode in (10,11):
        import dual_dsp_device
        result['service']=dual_dsp_device.lifetime(text)
        limit=result['service']['ticks']
    else:check('P1service:' not in text,'unexpected service mode')
    if mode in (2,3,4,5,6,7,8,9,10,11):
        check(result['firmware_layout_verified'] and result['directory_verified'],'SLPI load without survey')
        result.update(link_result(text,image,directory,limit))
        if mode>=3:
            import ssc_device
            result.update(ssc_device.parse(text,result,mode>=6,mode>=7))
    if mode>=4:
        import sensor_rpc_device
        result['rpc']=sensor_rpc_device.parse(text,result,mode)
    else:check('P1frpc:' not in text and 'P1sdma:' not in text,'unexpected sensor RPC')
    if mode>=6:
        import motion_device
        result['motion']=motion_device.parse(text,result,limit,unobserved=unobserved)
    else:check(all(x not in text for x in ('P1motion:','P1quality:','P1cal:','P1sdeny:','P1cm:','P1hid:')),'unexpected motion mode')
    if mode>=7:
        import fusion_device
        result['fusion']=fusion_device.parse(text,result)
    else:check(all(x not in text for x in ('P1decode:','P1trusted:','P1rot:','P1heading:','P1field:','P1att:')),'unexpected fusion mode')
    if mode>=8:
        import compass_device
        result['compass']=compass_device.parse(text,result)
    else:check(all(x not in text for x in ('P1initial:','P1bearing:','P1launch:','P1bridge:','P1lux:')),'unexpected compass mode')
    if mode<5:check('P1sfile:' not in text and 'P1sreg:' not in text,'unexpected sensor registry')
    if mode<3:check('P1ssc:' not in text and 'P1suid:' not in text,'unexpected SSC client')
    if mode not in (2,3,4,5,6,7,8,9,10,11):check(mode==1 and 'P1sensor:' not in text and 'P1island:' not in text,'unexpected DSP activity')
    if mode<9:check('P1pair:' not in text,'unexpected dual DSP run')
    return result

def final_race(previous,read,terminal,name='before-stop.log'):
    """Verify a racing final USB read against an independent complete join."""
    import dual_dsp_device
    raw,_=dual_dsp_device.finish(previous,terminal)
    check(len(read)==HEAD+RING and read[:HEAD]==previous[:HEAD],'different terminal read head')
    tail=read[HEAD:];anchor=tail[-4096:]
    end=raw.find(anchor)+len(anchor)
    check(raw.count(anchor)==1 and max(len(previous),HEAD+RING)<=end<len(raw) and
          end-len(previous)<=RING-65536,'unverified terminal read position')
    old=raw[end-RING:end]
    # The writer can replace only a contiguous prefix, starting at end.
    # Check every byte against the previous + terminal reconstruction.
    stop=next((i+1 for i in range(RING-1,-1,-1) if old[i]!=tail[i]),0)
    check(0<stop<=RING-65536 and end+stop<=len(raw) and tail==raw[end:end+stop]+old[stop:],
          'unconfirmed terminal read substitution')
    return dict(snapshot=name,bytes=len(read),repeated_prefix=stop,
                verified_through=end,sha256=hashlib.sha256(read).hexdigest())

def continuous(files,terminal=None):
    """Discard a redundant first-wrap or final read only with independent byte proof.

    compose_live_log samples len before copying the log. The writer can
    cross the first wrap during that copy, even while len is below capacity.
    Never use the disputed read to fill a gap. All overwritten bytes must
    reappear one ring later in a reconstruction that did not use this read.
    """
    parts=list(sequences(files))
    if len(parts)==1:return parts[0],[]
    check(len(parts)==2,'discontinuous hardware capture')
    a,b=parts
    if terminal and len(a)>=HEAD+RING and len(b)==RING and files[-1].name=='before-stop.log':
        _,mark,last=files[-1].read_bytes().partition(LIVE)
        check(mark and last[HEAD:]==b,'unexpected final read')
        # Several adjacent captures can each prove the preceding race, while
        # the last has no following live read. Prove every one again from
        # the terminal ring and a prefix reconstructed without any of them.
        for i in range(len(files)-1,0,-1):
            prior=list(sequences(files[:i]))
            if len(prior)!=1:continue
            first=prior[0]
            check(len(first)>=HEAD+RING and a.startswith(first),'different shutdown prefix')
            excluded=[]
            for f in files[i:]:
                _,mark,x=f.read_bytes().partition(LIVE)
                check(mark,'missing live marker')
                excluded.append(final_race(first,x,terminal,f.name))
            ends=[v['verified_through'] for v in excluded]
            check(all(x<=y for x,y in zip(ends,ends[1:])) and
                  (len(first)==len(a) if len(ends)==1 else ends[-2]==len(a)),'inconsistent read order')
            return first,excluded
        check(False,'no independently verified shutdown prefix')
    check(HEAD+65536<len(a)<HEAD+RING and len(b)>HEAD+RING and a[:HEAD]==b[:HEAD],
          'not a first-wrap capture')
    for i in range(1,len(files)-1):
        _,sep,x=files[i].read_bytes().partition(LIVE)
        if not sep or not len(a)<len(x)<HEAD+RING or not b.startswith(x):continue
        other=list(sequences(files[:i]+files[i+1:]))
        if len(other)!=1:continue
        raw=other[0]
        check(raw.startswith(a) and len(raw)>HEAD+RING,'short independent coverage')
        end=HEAD
        while end<len(a)-65536 and end+RING<len(raw) and raw[end+RING]==x[end]:
            end+=1
        check(end>HEAD and raw[HEAD:end]!=x[HEAD:end] and x[:HEAD]==raw[:HEAD] and
              x[end:]==raw[end:len(x)],'unproven first-wrap substitution')
        return raw,[dict(snapshot=files[i].name,bytes=len(x),repeated_prefix=end-HEAD,
                         sha256=hashlib.sha256(x).hexdigest())]
    check(False,'discontinuous hardware capture')

def report(n,*,retained_windows=False):
    check(0<n<=999,'trial number')
    e=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    check(re.fullmatch(r'\d{8}T\d{6}Z',e['run']) and e['manual_return_verified'] and
          e['installed_source']['data']=='ram' and e['returned_store']['installed_slot_verified'] and
          e['returned_store']['desktop'] and e['installed_source']['package']==e['returned_store']['package'] and
          e['complete_final_log'] and not e['kernel_panic_in_received_log'],'unverified return')
    d=PRIVATE/'runs'/e['run'];v=P/f'out/validated/ios-{n}'
    marker=(d/'slpi-survey').read_bytes()
    check(marker in (b'1\n',b'2\n',b'3\n',b'4\n',b'5\n',b'6\n',b'7\n',b'8\n',b'9\n',b'10\n'),'unsupported sensor run')
    mode=int(marker);flag={1:'--slpi-survey',2:'--slpi-link',3:'--slpi-ssc',4:'--slpi-rpc',5:'--slpi-files',6:'--slpi-motion',7:'--slpi-fusion',8:'--slpi-compass',9:'--slpi-audio',10:'--slpi-service'}[mode]
    extra=[]
    if (d/'gnss').is_file():
        extra=[{b'loc-v02-ram\n':'--gnss',b'loc-v02-standalone\n':'--gnss-standalone',b'loc-v02-joint\n':'--gnss-hardware',b'loc-v02-imu\n':'--gnss-imu',b'loc-v02-feel\n':'--gnss-feel',b'loc-v02-buzz\n':'--gnss-buzz',b'loc-v02-core\n':'--gnss-core',b'loc-v02-passive\n':'--gnss-passive'}[(d/'gnss').read_bytes()]]
    if (d/'orbit-file.json').is_file():
        check(extra in (['--gnss-core'],['--gnss-passive']),'wrong orbit trial')
        extra.append('--orbits')
    if (d/'gnss-m1').is_file():
        check(extra==['--gnss-passive','--orbits'] and (d/'gnss-m1').read_bytes()==b'query-first\n','wrong M1 trial')
        extra.append('--gnss-m1')
    check(d.resolve()==d and v.resolve()==v and
          json.loads((d/'returned-store.json').read_bytes())==e['returned_store'] and
          (v/'trial-args').read_text().splitlines()==['device','--installed',e['installed_source']['package'],
          '--profile','panel','--rtc','--ipa','2','--adaptive',flag]+extra,'wrong sensor profile')
    xn=unpack_xnup((d/'ios.xnup').read_bytes())
    check(set(xn)=={'cmdline','kernel','ramdisk','p1map'},'wrong carrier')
    cmd=xn['cmdline'][:-1].decode('ascii')
    check(('p1_xtra=1' in cmd.split())==('--orbits' in extra),'orbit workload disagreement')
    check(('p1_m1=1' in cmd.split())==('--gnss-m1' in extra),'START request mismatch')
    if extra:
        import gnss_inputs
        gnss_inputs.profile(cmd.split())
    slpi.profile(cmd.split(),mode);line=bootline.observed(cmd,(d/'kernel.log').read_bytes())
    for key,name,ref in (('kernel','kernel.macho','kernel_sha256'),('ramdisk','root-device.apfs','root_sha256')):
        check(xn[key]==(v/name).read_bytes() and digest(v/name)==e[ref],'different boot inputs')
    fs=reads(d,d)
    if retained_windows:
        import dual_dsp_device
        check(mode==10,'retention evidence requires a long service run')
        raw,merged=dual_dsp_device.retained_windows(fs,(d/'kernel.log').read_bytes())
        excluded=[];coverage=dict(merged)
    else:
        raw,excluded=continuous(fs,(d/'kernel.log').read_bytes() if mode==10 else None)
    if mode==10 and not retained_windows:
        import dual_dsp_device
        raw,merged=dual_dsp_device.finish(raw,(d/'kernel.log').read_bytes())
    if not retained_windows:
        coverage=dict(files=len(fs),bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
    text=raw[:raw.rfind(b'\n')+1].decode('utf8','replace').replace('\r','')
    check('System shell "com.apple.springboard" finished startup' in text and 'panic(cpu' not in text,'missing desktop')
    if mode>=9:
        import dual_dsp_device
        final=(d/'kernel.log').read_bytes()
        terminal=final.decode('utf8','replace').replace('\r','')
        text,proof=dual_dsp_device.separate(text,terminal)
    blob,facts=slpi.verify()
    result=dict(trial=n,run=e['run'],kernel_sha256=e['kernel_sha256'],root_sha256=e['root_sha256'],bootline=line,
        firmware_sha256=facts['firmware']['packed_sha256'],returned_store=e['returned_store'],
        coverage=coverage,**parse(text,blob,mode,unobserved=coverage.get('unobserved_motion_ticks')))
    if mode>=9:
        quiet='--gnss-passive' in extra
        check(quiet==('K20-P1-GNSS-passive' in text),'different capture workload')
        if quiet:
            import passive_loc
            result['passive']=passive_loc.observed(text)
            result['dual_dsp']=dual_dsp_device.verify(text,terminal,result,passive=True)
        else:result['dual_dsp']=dual_dsp_device.verify(text,terminal,result)
        if mode==10:
            result['coverage'].update(merged)
            service=result['service']
            hid=result['motion']['hid_last']
            endpoint=result['ssc']['endpoint']
            check(endpoint['opened']==endpoint['closed']==22 and len(hid)==3 and
                  all(r['disable']==r['reply']==1 and not (r['result'] or r['error'])
                      for r in result['ssc']['streams'].values()),'incomplete live SSC close')
            service['passed_finite_hid_window']=min(r['tick'] for r in hid.values())>24000
            service['compass_reports_after_100s']=result['compass']['last_delivery'].get('tick',0)>100
        result['coverage']['interleaved_status_records']=proof
        result['coverage']['kernel_log_sha256']=hashlib.sha256(final).hexdigest()
    if excluded:result['coverage']['omitted_redundant_reads']=excluded
    write_json(ROOT/f'evidence/p1/slpi-device-{n}.json',result)
    return result

if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('trial',type=int)
    ap.add_argument('--retained-windows',action='store_true',help='verify separate startup and shutdown windows of a long service run')
    args=ap.parse_args()
    r=report(args.trial,retained_windows=args.retained_windows)
    print({k:r[k] for k in ('trial','image','directory','session','shutdown','clean_link','ssc_announced') if k in r})
