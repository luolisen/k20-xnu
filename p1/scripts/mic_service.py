"""Verify the on-demand audio input service and temporary acoustic tests."""
from pathlib import Path
import json,os,re,subprocess
from snapshot import check,ROOT
from pack_ram import P,S
from ios_images import digest
import tavil_tx

C=Path('/Volumes/K20P1Build/build')
def tree_inputs(tree):
    av=tree/'bin/av-mic'
    check(tree==C/'userland/root-audio' and av.resolve()==av and
          digest(av)==digest(P/'out/probes/av-mic') and (tree/'etc/rc.jobs').read_bytes()==
          (ROOT/'p1/src/rc-av-mic').read_bytes(),'unexpected audio input test job')
    b=av.read_bytes()
    check(all(v in b for v in (b'p1_slim=10',b'K20/P1 ear pass=',b'K20/P1 band pass=',b'ufs_write=0',
          b'_AudioQueueNewInput',b'_AudioQueueDispose',b'AVAudioPlayer')),'missing AV input API')
    check(not any(v in b for v in (b'AVAudioRecorder',b'_fwrite',b'_fopen',b'_connect')),'unexpected sample export')
    plugin=(tree/'lib/HakiosAudio.driver/HakiosAudio').read_bytes()
    check(b'/dev/hakios-mic' in plugin and b"the microphone's first samples" in plugin,'wrong HAL driver')
    return dict(probe=digest(av),plugin=digest(tree/'lib/HakiosAudio.driver/HakiosAudio'),jobs=digest(tree/'etc/rc.jobs'))

def camera_tree(tree):
    """Rear-only RAM A/V workload. No front tuning, lift or radio job."""
    import front_preview as fp,audio_inputs
    check(tree==fp.TREE and not fp.verify(tree),'rear-only camera image required')
    ref=json.loads((ROOT/'evidence/p1/mic-service-174.json').read_text())
    check(ref['trial']==174 and ref['coverage']['run']=='20261220T150900Z' and
          ref['ios_capture_verified'] and ref['two_tone_response_verified'] and ref['dsp_shutdown']
          and [r['reusable'] for r in ref['returned']]==[1,1] and
          ref['source']['adc']==3 and ref['source']['channel']==135,'missing verified iOS input')
    ui=(tree/'lib/libp1.camera-health.dylib').read_bytes()
    check(all(v in ui for v in (b'P1race: rear-only',b'P1race: mode us=',b'P1race: start us=',b'P1race: well us=')),
          'wrong rear recording actions')
    decoder=(tree/'bin/cam-decode').read_bytes()
    check(all(v in decoder for v in (b'P1auddec: buffers=',b'_CMBlockBufferCopyDataBytes',
          b'_CMAudioFormatDescriptionGetStreamBasicDescription',b'P1decode: frames=')) and
          not any(v in decoder for v in (b'_fopen',b'_fwrite',b'_connect')),'unverified inline MOV reader')
    plugin=tree/'lib/HakiosAudio.driver/HakiosAudio'
    check(plugin.resolve()==plugin and digest(plugin)==digest(C/'userland/root-audio/lib/HakiosAudio.driver/HakiosAudio')
        and b'/dev/hakios-mic' in plugin.read_bytes(),'different audio driver')
    for source in audio_inputs.plan():
        dst=tree/'fw'/source.name
        check(dst.resolve()==dst and digest(dst)==digest(source),'mismatched camera audio firmware')
    return dict(audio=digest(plugin),decoder=digest(tree/'bin/cam-decode'),reference=ref['coverage']['sha256'])

def camera_args(args):
    profile=['cam=5','cam_session=1','cam_af=3','cam_warmup=4','cam_front_session=1','p1_ui_guard=1',
        'p1_camdiag=1','p1_av=1']
    check(all(args.count(v)==1 for v in profile+['touch_lat=1','power_policy=1','cpufreq=3','cpus=7']) and
          len({v.split('=')[0] for v in args})==len(args) and
          not any(v.startswith(('p1_slim=','p1_av=','rec_','p1_gsi=','p1_cut=')) and v!='p1_av=1'
                  and v!='p1_slim=10' for v in args),'incorrect joint camera options')
    isolated([v for v in args if v not in profile])

def inputs():
    d=json.loads((ROOT/'evidence/p1/slim-173.json').read_bytes())
    check(d['trial']==173 and d['run']=='20261220T145946Z' and d['level']==9 and
          d['clock_sequence_verified'] and d['handset']['pcm_transport_verified'] and
          d['handset']['dual_channel_activity'] and d['handset']['pcm']['consumed']==150 and
          d['orderly_shutdown'] and not d['ngd_events']['bad'] and d['ngd_events']['reconfig']==4,
          'missing verified handset recording transport')
    import board_inputs as board
    import xml.etree.ElementTree as ET
    main=board.mixer(ET.parse(board.INPUT/'vendor/etc/mixer_paths_tavil.xml'),'main-mic')
    check(main['AMIC MUX5']=='ADC3' and main['ADC MUX5']=='AMIC','unexpected primary microphone')
    tx=tavil_tx.verify()
    check(tx['route']['adc']==[3,1] and tx['route']['shared_channels']==[135,136],'unexpected channel order')
    return dict(reference=d['coverage']['analysed_sha256'],adc=3,channel=135,rate=48000)

def isolated(args):
    check(not any(v.startswith('p1_av=') for v in args),'use verified camera profile')
    from tavil_capture import isolated as verify
    sound=[v for v in args if v.startswith('sound')]
    check(sorted(sound)==['sound=4','sound_below=240','sound_gain=0'],'wrong guarded playback settings')
    verify([v for v in args if not v.startswith('sound')])

def rows(t,regex,keys):
    return [dict(zip(keys.split(),map(int,m.groups()),strict=True)) for m in re.finditer(regex,t,re.M)]

def band_lines(t):
    # Old probes used a separate printf for each group. Accept an intact
    # SpringBoard timestamp after 5 full groups, or a single continuation
    # after the exact reset / NGD close triplet. Do not supply missing bins.
    row=r' \d+/\d+/\d+/\d+'
    begin=r'^K20/P1 band pass=[12] bin=\d+'
    t=re.sub('('+begin+'(?:'+row+'){5})'+
             r'(?=20\d\d-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3,6} SpringBoard\[\d+:\d+\] )',r'\1\n',t,flags=re.M)
    middle=r'(P1reset: code=\d+ [^\n]+\nP1cap: pre valid=\d+ [^\n]+\nP1cap: done code=\d+ [^\n]+\n)'
    return re.sub('('+begin+'(?:'+row+'){4})'+middle+'('+row+')$',r'\2\1\3',t,flags=re.M)

def bands(t,pass_no):
    t=band_lines(t)
    out=[]
    for m in re.finditer(r'^K20/P1 band pass='+str(pass_no)+r' bin=(\d+)((?: [0-9]+/[0-9]+/[0-9]+/[0-9]+){1,5})$',t,re.M):
        check(int(m[1])==len(out),'missing 100 ms bins')
        for sample in m[2].split():
            peak,rms,low,high=map(int,sample.split('/'))
            check(peak<=32768 and rms<=1000*peak and max(low,high)<=2000*peak,'invalid band amplitudes')
            out.append((peak,rms,low,high))
    return out

def acoustic(b,pass_no):
    """Require two distinct bursts in the requested order, quiet beforehand.
    Compare coherent amplitude with the other band and each band's baseline.
    The controller does not infer direction, call quality or calibration."""
    from statistics import median
    check(pass_no in (1,2) and len(b)<=96,'invalid acoustic pass')
    if len(b)<40:return dict(pattern=False,reason='short input')
    first,second=(2,3) if pass_no==1 else (3,2)
    baseline=[median(x[k] for x in b[8:17]) for k in (first,second)]
    def band(start,k):
        return int(median(x[k] for x in b[start:start+6]))
    def contrast(a,other,floor):return a/max(100,other,floor)
    best=None
    for j in range(18,min(len(b)-20,44)):
        for delta in range(13,18):
            h=j+delta
            if h+6>len(b):continue
            a,ao,c,co=band(j,first),band(j,second),band(h,second),band(h,first)
            score=min(contrast(a,ao,baseline[0]),contrast(c,co,baseline[1]))
            if not best or score>best[0]:best=(score,j,h,a,ao,c,co)
    if not best:return dict(pattern=False,reason='missing burst windows')
    score,j,h,a,ao,c,co=best
    return dict(pattern=bool(score>=5 and min(a,c)>=1000),frequency_hz=[650,1150] if pass_no==1 else [1150,650],
                window_bin=[j,h],amplitude_milli=[a,c],other_milli=[ao,co],baseline_milli=baseline,
                contrast_min=round(score,3),peak=max(row[0] for row in b),bins=len(b))

def collect(n,returned=False):
    from snapshot import PRIVATE
    import camera_cycles as cam,field_link,hashlib
    m=re.match(r'\d\d:\d\d:\d\dZ run (\d{8}T\d{6}Z) ios DEBUG\n',(P/f'logs/phone-ios-{n}.log').read_text())
    check(m,'missing trial header')
    run=PRIVATE/'runs'/m[1]
    directory=PRIVATE/'observations'/str(n)/'log' if returned else run
    fs=field_link.reads(directory,run) if returned else sorted(directory.glob('live-*.log'),key=lambda p:int(p.stem[5:]))
    sections=list(cam.sequences(fs))
    check(len(sections)==1,'incomplete continuous observation')
    data=sections[0]
    text=data[:data.rfind(b'\n')+1].decode('utf8','replace').replace('\r','')
    return text,dict(run=run.name,files=len(fs),bytes=len(data),sha256=hashlib.sha256(data).hexdigest())

def service(t):
    dev=rows(t,r'^P1input: device=([01]) rate=(\d+) channels=(\d+) adc=(\d+)$','ready rate channels adc')
    opens=rows(t,r'^P1input: open session=(\d+)$','session')
    closes=rows(t,r'^P1input: close session=(\d+) filled=(\d+) taken=(\d+) late=(\d+) short=(\d+) empty=(\d+)$',
                'session filled taken late short empty')
    finishes=rows(t,r'^P1input: finish session=(\d+) safe=(\d+) periods=(\d+) frames=(\d+) fault=(\d+) release=(\d+) irq=(\d+) bad=(\d+)$',
                  'session safe periods frames fault release irq bad')
    returned=rows(t,r'^P1input: returned session=(\d+) reusable=([01])$','session reusable')
    hal=rows(t,r"hakios: audio: the microphone stops: (\d+)\.(\d+) s asked for, (\d+)\.(\d+) s of it from the kernel \(peak (\d+) of 32768\), (\d+) reads short",
             'want hundredths taken heard_hundredths peak short')
    passes=[]
    for i in (1,2):
        b=bands(t,i)
        info=rows(t,rf'^K20/P1 ear pass={i} active=(\d+) builtin=(\d+) rate=(\d+) volume=(\d+) err=(-?\d+)$','active builtin rate volume error')
        start=rows(t,rf'^K20/P1 ear pass={i} input=(\d+) status=(-?\d+) builtin=(\d+)$','input status builtin')
        result=rows(t,rf'^K20/P1 ear pass={i} end=(-?\d+) played=(\d+) ms=(\d+) bins=(\d+) errors=(\d+) stop=(-?\d+) dispose=(-?\d+) closed=(\d+)$',
                    'status played ms bins errors stop dispose closed')
        check(max(len(info),len(start),len(result))<=1,'duplicate pass')
        if result:check(result[0]['bins']==len(b),'lost band observations')
        passes.append(dict(number=i,session=info,start=start,end=result,observed=acoustic(b,i)))
    return dict(device=dev,opens=opens,closes=closes,finishes=finishes,returned=returned,hal=hal,passes=passes)

def lifecycle(t,ordinal,session):
    import slim_device as sd,tavil_wake,tavil_capture
    begin='P1input: begin session=%d\n'%session;end='P1input: returned session=%d '%session
    check(t.count(begin)==t.count(end)==1 and t.index(begin)<t.index(end),'input lifetime')
    block=t.split(begin,1)[1].split(end,1)[0]
    # The console is shared. Identify each complete diagnostic from its
    # prefix, including a whole line inserted into another driver's output.
    block=re.sub(r'(?<=[^\n])(?=P1(?:pcm|amic|slim|input|cap|tavil|reset|rail|wcd): )','\n',block)
    q=list(sd.REPLY.finditer(block))
    check(len(q)==3 and all(tuple(map(int,r.groups()[:7]))==
        (32 if k==0 else 33,3*ordinal+k+1,0,1,0,0,0) for k,r in enumerate(q)) and
        sd.POWER.findall(block)==[('1','1','1')] and sd.END.findall(block)==[('1','0','1')],'unverified ADSP grant')
    cap=sd.capability(block,q[1].end(),q[2].start(),1)
    last=sd.CAP_PRE.search(block).start()
    power=tavil_wake.decode(block,q[1].end(),last)
    ident=sd.decode_tavil(block,q[1].end(),last,1,True)
    wcd=tavil_capture.decode(block,ident,power)
    check(cap['code']==0 and cap['restored'] and power['rollback_verified'] and
          wcd['register_sequence_verified'],'incomplete hardware cleanup')
    cmds=rows(block,r'^P1amic: chan step=(\d+) op=(\d+) tid=(\d+) reply=(\d+) status=(\d+)$','step op tid reply status')
    check([(r['step'],r['op']) for r in cmds]==[(7,0),(7,1),(8,2),(8,3),(11,2),(11,3),(14,4),(14,3)] and
          all(r['reply']==1 and r['status']&32 and 7<=r['tid']<=254 for r in cmds) and
          len({r['tid'] for r in cmds})==len(cmds),'unverified channel requests')
    check(block.count('P1amic: end step=13 conn=2 early=3 live=3 pcm=1 closed=1 remove=3 restored=1 off=1 us=')==1 and
          block.count('P1amic: bus code=0 stage=15 ifd=0 ')==1 and 'P1pcm: reject' not in block and
          'P1pcm: event' not in block and 'P1amic: irq phase=1 pending=0/0 source=0/0' in block,'unverified stream stop')
    v=rows(block,r'^P1pcm: end stage=12 sent=(\d+) events=(\d+) consumed=(\d+) frames=(\d+) layout=(\d+) fault=0 rollback=0 reserved=0 energy=(\d+)/(\d+)$','sent events periods frames layout left right')
    check(len(v)==1 and v[0]['periods']>0 and v[0]['periods']<=v[0]['events']<=v[0]['sent']==v[0]['periods']+8 and
          v[0]['frames']==960*v[0]['periods'] and v[0]['layout'] in (1,2) and 0<min(v[0]['left'],v[0]['right'])
          <=max(v[0]['left'],v[0]['right'])<=32768**2*v[0]['frames'],'invalid live PCM')
    return dict(session=session,qmi_transactions=[int(k[2]) for k in q],channel_acks=len(cmds),
                codec=ident['id'],pcm=v[0],ngd_restored=True,clock_and_power_restored=True)

def evaluate(t):
    r=service(t)
    check(r['device']==[dict(ready=1,rate=48000,channels=1,adc=3)] and
          all(len(r[name])==2 for name in ('opens','closes','returned','finishes','hal')) and
          t.count('the microphone is listened to (/dev/hakios-mic: open)')==2 and
          t.count('P1input: begin session=')==2 and t.count('P1input:')==11,'incomplete service log')
    first=rows(t,r"hakios: audio: the microphone's first samples, (\d+)\.(\d+) s after the input started",'s frac')
    check(len(first)==2,'missing first callback time')
    r['hardware']=[]
    for k in range(2):
        n=k+1;h=r['hal'][k];c=r['closes'][k];f=r['finishes'][k]
        check(r['opens'][k]==dict(session=n) and c['session']==f['session']==n and
              r['returned'][k]==dict(session=n,reusable=1) and f['safe'] and not any(f[q] for q in ('fault','release','bad'))
              and f['irq']>0 and f['frames']==f['periods']*960 and c['taken']+c['late']<=c['filled']<=f['frames']
              and 0<=f['frames']-c['filled']<=960 and not c['short'] and not c['late'],'incorrect input lifetime')
        check(0<h['peak']<=32768 and not h['short'] and c['taken']//480==100*h['taken']+h['heard_hundredths'] and
              0<c['taken']<=480*(100*h['want']+h['hundredths']+1),'HAL frame count')
        hw=lifecycle(t,k,n)
        check(hw['pcm']['frames']==f['frames'],'PCM totals disagree')
        hw['first_samples_ms']=1000*first[k]['s']+10*first[k]['frac']
        r['hardware'].append(hw)
        a=r['passes'][k]
        check(len(a['session'])==len(a['start'])==len(a['end'])==1 and
            all(a['session'][0][v] for v in ('active','builtin','volume')) and a['session'][0]['rate']==48000 and
            a['start'][0]==dict(input=1,status=0,builtin=1),'wrong AV route')
        end=a['end'][0]
        check(end['played'] and end['ms']>=2200 and end['closed'] and not any(end[v] for v in ('status','errors','stop','dispose'))
              and end['bins']>=60,'app trial incomplete')
    r.update(ios_capture_verified=True,two_tone_response_verified=all(q['observed']['pattern'] for q in r['passes']),
        user_speech_checked=False,video_recording_checked=False,raw_samples_retained=False)
    return r

def startup(t,hardware):
    rows_=rows(t,r'^P1hpf: session=(\d+) first=(\d+) due=(\d+) done=(\d+) periods=(\d+) peak=(\d+) nonzero=(\d+) varying=(\d+)$',
               'session first due done periods peak nonzero varying')
    if 'P1hpf:' not in t:return None
    check(len(rows_)==t.count('P1hpf:')==len(hardware),'missing startup record')
    for r,h in zip(rows_,hardware,strict=True):
        n=r['periods']
        check(r['session']==h['session'] and 0<r['first']<r['due']<=r['done'] and r['due']>=300000 and
              0<n<=h['pcm']['periods'] and r['varying']<=n and r['nonzero']<=n*960 and
              0<=r['peak']<=32768 and bool(r['nonzero'])==bool(r['peak']) and
              r['first']<=1000*(h['first_samples_ms']+10),'invalid early input statistics')
    return dict(sessions=rows_,before_restore_all_vary=all(a['varying']==a['periods'] and
                a['peak'] and a['nonzero'] for a in rows_),no_full_scale=all(a['peak']<32767 for a in rows_),
                first_hal_ms=[h['first_samples_ms'] for h in hardware])

def report(n):
    from pack_ram import unpack_xnup
    from snapshot import PRIVATE
    from store_recovery import write_json
    from hashlib import sha256
    t,coverage=collect(n,True)
    run=PRIVATE/'runs'/coverage['run']
    e=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_text())
    x=unpack_xnup((run/'ios.xnup').read_bytes());args=x['cmdline'].rstrip(b'\0').decode().split()
    isolated(args)
    trial=P/f'out/validated/ios-{n}'
    check(e['manual_return_verified'] and e['installed_source']['data']=='ram' and e['returned_store']['installed_slot_verified']
          and e['run']==run.name and e['complete_final_log'] and not e['kernel_panic_in_received_log'] and
          args.count('p1_slim=10')==1 and (run/'slim-probe').read_text()=='10\n' and
          (trial/'trial-args').read_text().splitlines().count('--tavil-service')==1,'unverified input session')
    for key,file,expected in [('kernel','kernel.macho','kernel_sha256'),('ramdisk','root-audio.apfs','root_sha256')]:
        check(x[key]==(trial/file).read_bytes() and sha256(x[key]).hexdigest()==e[expected],'recording trial bytes')
    audio=e['audio']
    check(audio['shutdown'] and audio['apr_ready'] and audio['engagement_and_clock'] and audio['board_readback'] and
          not any(audio['feeder'][k] for k in ('failed','errors','underflows')),'unverified playback path')
    info=dict(trial=n,coverage=coverage,kernel_sha256=e['kernel_sha256'],root_sha256=e['root_sha256'],
              source=inputs(),feeder=audio['feeder'],dsp_shutdown=True,**evaluate(t))
    start=startup(t,info['hardware'])
    if b'P1hpf: session=' in x['kernel']:
        check(start,'missing startup timing');info['startup']=start
    write_json(ROOT/f'evidence/p1/mic-service-{n}.json',info)
    return info

if __name__=='__main__':
    import argparse
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('trial',type=int);os.umask(0o077)
    data=report(ap.parse_args().trial)
    print(data['trial'],data['ios_capture_verified'],data['two_tone_response_verified'],data['hardware'])
