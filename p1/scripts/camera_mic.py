"""Independent checks for Camera.app input, RPMh handoff and decoded MOV PCM.
No media, sample values, file paths or device identifiers enter the report.
"""
import argparse,hashlib,json,re
from snapshot import ROOT,PRIVATE,check
from store_recovery import write_json
import camera_trap as trap,mic_service as mic,camera_roundtrip as video
from pack_ram import unpack_xnup,P

BOB=r'^P1bob: owner=([12]) acquire=([01]) op=([0-4]) before=([0-3]) after=([0-3]) dirty=([0-7]) ok=([01])$'
AUDIO=(r'^P1auddec: buffers=(\d+) packets=(\d+) frames=(\d+) rate=(\d+) channels=(\d+) span_us=(-?\d+) '
       r'offset_us=(-?\d+) gap_us=(\d+) peak=(\d+) nonzero=(\d+) changes=(\d+) active=(\d+) first=(-?\d+) '
       r'bad=(\d+) complete=([01]) stable=([01]) error=(-?\d+) ok=([01])$')

def votes(t):
    rows=mic.rows(t,BOB,'owner acquire op before after dirty ok')
    state=shared=cam=audio=0
    check(len(rows)==t.count('P1bob:') and rows,'missing or partial AP vote history')
    for v in rows:
        owner=v['owner']
        check(v['ok'] and v['before']==state and bool(state&owner)!=bool(v['acquire']),'unbalanced AP request')
        after=state^owner
        op=(2 if state else 1) if v['acquire'] else (3 if after else 4)
        check(v['op']==op and v['after']==after and v['dirty']==(7 if after else 0),'unexpected AP rail write')
        shared+=int(after==3)
        if v['acquire']:
            cam+=int(owner==1)
            audio+=int(owner==2)
        state=after
    check(not state,'outstanding AP request')
    return dict(camera=cam,mic=audio,overlaps=shared,returned=True,steps=rows)

def decode(t,v):
    a=mic.rows(t,AUDIO,'buffers packets frames rate channels span_us offset_us gap_us peak nonzero changes active first bad complete stable error ok')
    if len(a)!=1 or t.count('P1auddec:')!=1 or 'P1audstatus:' in t:return dict(decoded=False,variable=False,rows=a)
    x=a[0]
    n=x['frames']*x['channels']
    variable=0<x['peak']<=32768 and 0<x['nonzero']<=n and 0<x['changes']<=n-x['channels'] and (
        0<x['active']<=x['buffers'] and 0<=x['first']<x['frames'])
    timing=bool(x['rate'] in (44100,48000) and 0<x['span_us'] and
        abs(x['frames']*1000000-x['span_us']*x['rate'])<=100*x['rate'] and x['gap_us']<=100 and
        abs(x['offset_us'])<=100000 and abs(x['span_us']-v.get('final_duration_ms',0)*1000)<=100000)
    ok=bool(v.get('video_decode_verified') and x['complete']==x['stable']==x['ok']==1 and not x['bad'] and
        not x['error'] and 0<x['packets']==v.get('track_samples') and 0<x['buffers']<=x['frames'] and
        x['channels'] in (1,2) and x['rate'] in (44100,48000) and x['span_us']>0 and
        t.index('P1decode:')<t.index('P1auddec:')<t.index('argv[1] = K20-P1-front-complete'))
    return dict(decoded=ok,variable=bool(ok and variable),timeline=bool(ok and timing),rows=a)

def recording(t,v):
    """Require actual HAL delivery from a continuous input spanning the shutter."""
    b=votes(t);s=mic.service(t);dec=decode(t,v)
    check(s['device']==[dict(ready=1,rate=48000,channels=1,adc=3)] and
          all(len(s[key])==b['mic'] for key in ('opens','closes','finishes','returned','hal')) and
          t.count('P1input:')==1+5*b['mic'] and t.count('the microphone is listened to (/dev/hakios-mic: open)')==b['mic'],
          'partial service history')
    check(t.count('P1race: start us=')==t.count('P1race: stop us=')==1,'no unique recording interval')
    start=t.index('P1race: start us=');stop=t.index('P1race: stop us=')
    first=list(re.finditer(r"hakios: audio: the microphone's first samples, (\d+)\.(\d\d) s after the input started",t))
    check(len(first)==b['mic'],'missing HAL time')
    hardware=[];over=[]
    for j in range(b['mic']):
        n=j+1;c=s['closes'][j];f=s['finishes'][j];h=s['hal'][j]
        check(s['opens'][j]['session']==c['session']==f['session']==n and
              f['safe'] and not (f['fault'] or f['release'] or f['bad']) and f['irq'] and
              s['returned'][j]==dict(session=n,reusable=1),'unverified recording close')
        hw=mic.lifecycle(t,j,n)
        check(hw['pcm']['frames']==f['frames']==960*f['periods'] and
              c['taken']<=c['filled']<=f['frames']<=c['filled']+960 and not (c['late'] or c['short'] or h['short']) and
              0<h['peak']<=32768 and c['taken']//480==100*h['taken']+h['heard_hundredths'],'lost input frames')
        hw.update(first_ms=int(first[j][1])*1000+10*int(first[j][2]),taken=c['taken'],peak=h['peak'])
        hardware.append(hw)
        opened=t.index('P1input: open session=%d\n'%n)
        closed=t.index('P1input: close session=%d '%n)
        if opened<first[j].start()<start<stop<closed and c['taken']*1000>=48000*v.get('final_duration_ms',0):
            over.append(n)
    ordering=bool(len(over)==1 and b['overlaps'] and b['returned'] and
        t.count('P1bob: owner=1 acquire=')==2*b['camera'] and t.count('P1bob: owner=2 acquire=')==2*b['mic'])
    return dict(hardware=hardware,rail=b,pcm=dec,recording_sessions=over,
        shared_capture_verified=ordering,audio_content_verified=bool(ordering and dec['variable'] and dec['timeline'] and
        v['automated_recording_verified']),source_recognition_tested=False,speech_quality_tested=False)

def report(n):
    e=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    root=PRIVATE/'runs'/e['run']
    archive=P/f'out/validated/ios-{n}'
    data=unpack_xnup((root/'ios.xnup').read_bytes())
    args=data['cmdline'].rstrip(b'\0').decode().split()
    mic.camera_args(args)
    check('p1_slim=10' in args and e['manual_return_verified'] and e['returned_store']['installed_slot_verified'] and
          e['installed_source']['data']=='ram' and e['audio']['shutdown'] and e['complete_final_log'] and
          not e['kernel_panic_in_received_log'] and (root/'camera-mic').read_bytes()==b'rear-10\n' and
          (root/'slim-probe').read_text()=='10\n' and (root/'audio-probe').read_text()=='1 4\n','unexpected A/V trial')
    for k,f in [('kernel','kernel.macho'),('ramdisk','root-camfront.apfs')]:
        check(data[k]==(archive/f).read_bytes() and hashlib.sha256(data[k]).hexdigest()==
              e['kernel_sha256' if k=='kernel' else 'root_sha256'],'wrong A/V payload')
    doc=video.collect(n);parts=trap.read(e['run'])
    check(len(parts)==len(doc['intervals'])==1 and [hashlib.sha256(parts[0]).hexdigest()]==doc['span_sha256'],
          'A/V requires a continuous log')
    t=parts[0].decode(errors='replace').replace('\r','')
    check('p1travel: leg=' not in t and 'p1front: cycle=' not in t and 'p1ui-owner: physical' not in t,'unexpected camera use')
    v=doc['intervals'][0];r=recording(t,v)
    output={k:doc[k] for k in ('trial','run','kernel_sha256','root_sha256','span_sha256','trap_summary')}
    output.update(r,video_verified=doc['verified'],sensors=v['video_sensors'],video_frames=v['decoder'][0]['frames'] if v['decoder'] else None,
        duration_ms=v.get('final_duration_ms'),dsp_shutdown=True,verified=bool(doc['verified'] and
        v['video_sensors']==['rear'] and r['audio_content_verified']),
        limits=['Variable decoded PCM and continuous microphone service do not identify the source or establish speech quality.',
                'Temporary RAM recording only. Neither installed Camera nor Photos persistence is tested.'])
    write_json(ROOT/f'evidence/p1/camera-mic-{n}.json',output)
    return output
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('trial',type=int)
    r=report(ap.parse_args().trial)
    print(r['trial'],r['verified'],r['hardware'],r['pcm'],r['rail']['overlaps'])
