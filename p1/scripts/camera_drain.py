"""Summarize the original 20F66 graph-stop callbacks and bounded writer stacks.
No joins between different intervals or across a mediaserverd restart.
"""
import argparse,collections,hashlib,json,re
import camera_graph_abi as abi,camera_trap as trap,camera_cycles as cam
from snapshot import ROOT,check
from store_recovery import write_json

START=re.compile(r'^P1drain: begin node=BWGraph us=(\d+)$',re.M)
EXIT=re.compile(r'^P1drain: end node=BWGraph ok=([01]) elapsed=(\d+)$',re.M)
LIVE=re.compile(r'^P1drain: timeout (input|output)=(\w+) live=([01]) site=([1-5])$',re.M)
BUSY=re.compile(r'^P1writer: busy=(movie|audio|orientation) id=(\d+) elapsed=(\d+) rc=(-?\d+) frames=(\d+)$',re.M)
FRAME=re.compile(r'^P1writer: id=(\d+) frame=(\d+) code=([\da-f]+)$',re.M)
SAMPLE=re.compile(r'^P1sample: node=(movie|audio|orientation) n=(\d+) us=(\d+) type=([0-9a-f]{8}) codec=([0-9a-f]{8}) count=(-?\d+) pts=(-?\d+)/(-?\d+)/(\d+) dur=(-?\d+)/(-?\d+)/(\d+) rate=(\d+) ch=(\d+) bpf=(\d+)$',re.M)
def sample_rows(t):
    def fourcc(v):
        b=bytes.fromhex(v)
        return b.decode('ascii') if all(32<=x<127 for x in b) else v
    rows=[]
    for m in SAMPLE.finditer(t):
        node,n,now,media,codec,*rest=m.groups()
        count,pts,scale,flags,duration,dscale,dflags,rate,channels,bpf=map(int,rest)
        def microseconds(n,d,f):
            return round(n*1000000/d,3) if (f&1 and not f&28 and d>0) else None
        rows.append(dict(node=node,n=int(n),at_us=int(now),media=fourcc(media),codec=fourcc(codec),samples=count,
            pts=[pts,scale,flags],duration=[duration,dscale,dflags],rate_hz=rate,channels=channels,bytes_per_frame=bpf,
            pts_us=microseconds(pts,scale,flags),duration_us=microseconds(duration,dscale,dflags)))
    # USB console output can interrupt a writer trace in mid-line. Only
    # classify the missing record if its node header is still unambiguous.
    missing=[line for line in t.splitlines() if 'P1sample:' in line and not SAMPLE.fullmatch(line)]
    known_movie=bool(missing and all(line.startswith('P1sample: node=movie n=') and
                     line.count('P1sample:')==1 for line in missing))
    complete=len(rows)==t.count('P1sample:')
    return dict(complete=complete,unparsed=t.count('P1sample:')-len(rows),
                pcm_headers_complete=complete or (known_movie and len(rows)+len(missing)==t.count('P1sample:')),samples=rows)
def methods(t):
    have=set(re.findall(r'^hakios: mediaserverd: -\[(BW\w+ [^\]]+)\] replaced$',t,re.M))
    want=[re.sub(r'\([^)]+\)','',key) for key in abi.METHODS]
    return {k:k in have for k in want}

def compressor(t):
    have=set(re.findall(r'^hakios: mediaserverd: -\[(BW\w+ [^\]]+)\] replaced$',t,re.M))
    result=dict(installed={k:k in have for k in abi.VIDEO_METHODS},refused='P1codec: refused' in t)
    patterns={
        'input':r'input n=(\d+) us=(\d+) image=([01]) width=(\d+) height=(\d+) format=([\da-f]{8}) pts=(-?\d+)/(-?\d+)/(\d+)',
        'config':r'config n=(\d+) codec=(\w+) width=(-?\d+) height=(-?\d+) spec=(-?\d+) require=(-?\d+) enable=(-?\d+) id=(-?\d+) props=(-?\d+) reorder=(-?\d+) rate=(-?\d+)',
        'returned':r'returned n=(\d+) elapsed=(\d+) session=(-?\d+) ready=(-?\d+) encoded=(-?\d+) emitted=(-?\d+)',
        'movie':r'movie n=(\d+) us=(\d+) codec=([\da-f]{8}) bytes=(\d+) ready=([01])',
        'errors':r'error n=(\d+) us=(\d+) code=(-?\d+) site=([\da-f]+)',
        'totals':r'totals us=(\d+) input=(\d+) returned=(\d+) images=(\d+) errors=(\d+) vide=(\d+) payload=(\d+) soun=(\d+) other=(\d+)'}
    labels={'input':'n us image width height format pts scale flags','config':'n codec width height spec require enable id props reorder rate',
            'returned':'n elapsed session ready encoded emitted','movie':'n us codec bytes ready','errors':'n us code site',
            'totals':'us input returned images errors vide payload soun other'}
    for k,p in patterns.items():
        result[k]=[{label:value if label in ('site','format','codec') else int(value)
                   for label,value in zip(labels[k].split(),m,strict=True)}
                   for m in re.findall('^P1codec: '+p+'$',t,re.M)]
    result['trace_complete']=bool(result['totals'] and not result['refused'] and
        sum(len(result[k]) for k in patterns)==t.count('P1codec:') and
        all(s['returned']<=s['input'] and s['images']<=s['input'] and s['payload']<=s['vide'] for s in result['totals']))
    return result

def writer(s):
    counts=[dict(node=node,entered=int(n),returned=int(m),overflow=int(lost),us=int(now))
        for node,n,m,lost,now in re.findall(
           r'^P1writer: node=(movie|audio|orientation) entered=(\d+) returned=(\d+) overflow=(\d+) us=(\d+)$',s,re.M)]
    calls=[];frames=FRAME.findall(s)
    check(len(frames)==s.count('P1writer: id=') and len(BUSY.findall(s))==s.count('P1writer: busy='),'partial writer trace')
    for node,seq,elapsed,rc,n in BUSY.findall(s):
        pcs=[(int(j),int(a,16)) for k,j,a in frames if k==seq]
        check(0<=int(n)<=26 and all(j<int(n) for j,a in pcs) and
              [j for j,a in pcs]==sorted(set(j for j,a in pcs)),'inconsistent writer frame list')
        calls.append(dict(node=node,seq=int(seq),elapsed_us=int(elapsed),rc=int(rc),walked=int(n),
            frames=[trap.resolve(a,0,'pc' if not j else 'lr' if j==1 else 'return%d'%(j-2)) for j,a in pcs]))
    check(sum(len(v['frames']) for v in calls)==len(frames),'unpaired writer frames')
    return dict(counts=counts,occupied=calls)

def graph(s):
    begin=int(START.match(s)[1])
    success=EXIT.search(s)
    died=re.search(cam.MEDIA_CRASH,s)
    close=min([m.end() for m in (success,died) if m]+[len(s)])
    s=s[:close]
    events=LIVE.findall(s)
    active=collections.Counter(re.findall(r'^P1drain: timeout sink=(\w+) active=1$',s,re.M))
    eods=collections.Counter(re.findall(r'^P1drain: output node=(\w+) us=\d+$',s,re.M))
    links=[]
    for i,(kind,node,live,site) in enumerate(events):
        if site!='1' or kind!='input' or live!='1':continue
        peer=events[i+1] if i+1<len(events) else None
        paired=peer and peer[0]=='output' and peer[3]=='2'
        links.append(dict(input=node,upstream=peer[1] if paired else None,upstream_live=peer[2]=='1' if paired else None))
    flags=re.findall(r'^P1drain: timeout (?:input|output)=',s,re.M)
    return dict(begin_us=begin,returned=bool(success and success.end()<=close),
        elapsed_us=int(success[2]) if success and success.end()<=close else None,
        ok=bool(success and success[1]=='1' and success.end()<=close),timeout=bool(events or active),
        media_exit=bool(died and died.end()<=close),active_sink_checks=dict(active),live_input_links=links,
        timeout_trace_complete=bool(len(events)==len(flags) and all(v['upstream'] for v in links)),
        sink_inputs_live=sum(x[2:] == ('1','5') for x in events),end_of_live_output=dict(eods),
        movie_eod_enter=s.count('P1drain: movie begin '),movie_eod_exit=s.count('P1drain: movie end '),
        audio_stop_us=[int(v) for v in re.findall(r'^P1drain: end node=BWAudioSourceNode ok=1 elapsed=(\d+)$',s,re.M)],
        writer=writer(s))
def inspect(t):
    starts=list(START.finditer(t))
    graphs=[graph(t[m.start():starts[i+1].start() if i+1<len(starts) else len(t)]) for i,m in enumerate(starts)]
    return dict(installed=methods(t),writer_refused='P1writer: refused' in t,timing=sample_rows(t),compressor=compressor(t),
        writer_callbacks={k:max([int(v) for v in re.findall(r'^P1writer: enter='+k+r' n=(\d+) us=\d+$',t,re.M)] or [0])
            for k in ('movie','audio','orientation')},
        stops=graphs,retained_viewfinder=[int(v) for v in re.findall(r'^P1race: keep finder us=(\d+)$',t,re.M)],
        user_took_over='p1ui-owner: physical input' in t,
        polls_with_mic_open=t.count('the microphone is listened to (/dev/hakios-mic: open)'),
        polls_with_mic_missing=t.count('the microphone is listened to (/dev/hakios-mic: No such file or directory)'))
def collect(n):
    src=json.loads((ROOT/f'evidence/p1/camera-save-{n}.json').read_bytes())
    spans=trap.read(src['run'])
    check(src['trial']==n and [hashlib.sha256(b).hexdigest() for b in spans]==src['span_sha256'],'mismatched capture input')
    result=dict(trial=n,run=src['run'],root_sha256=src['root_sha256'],kernel_sha256=src['kernel_sha256'],
        span_sha256=src['span_sha256'],continuous_log=len(spans)==1,
        intervals=[inspect(b.decode(errors='replace').replace('\r','')) for b in spans],
        limits=['Timeout sites are the native graph diagnostic reads. Repeated checks of a sink need not represent separate objects.',
                'A live input opposite a closed output can still have queued work. Callback occupancy is a point sample, not a diagnosis.',
                'Frames refer only to mapped shared-cache text. No samples or filenames are collected.'])
    write_json(ROOT/f'evidence/p1/camera-drain-{n}.json',result)
    return result
if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('n',type=int)
    for r in collect(a.parse_args().n)['intervals']:
        print('installed',sum(r['installed'].values()),'takeover',r['user_took_over'],'kept',r['retained_viewfinder'])
        for g in r['stops']:
            print('graph',g['begin_us'],'elapsed',g['elapsed_us'],'eod',g['movie_eod_enter'],g['movie_eod_exit'],
                 'timeout',g['timeout'],'active',g['active_sink_checks'],'live inputs',g['sink_inputs_live'])
            for v in g['writer']['occupied']:
                print(v['node'],v['elapsed_us'],[k.get('nearest_symbol') for k in v['frames']])
