"""Replay a touched Camera.app run separately from the hands-off URL tests."""
import json,re
from camera_abi import T,symbol_table
from camera_lifetime import events as workers
from camera_liveness import BEGIN,END,SWAP,TOUCH
from camera_scanout import intervals
from camera_health import events,lifetime
from camera_queue import SOURCE,sink,source_history
from camera_cycles import sequences,callbacks
from snapshot import ROOT,PRIVATE,check
from store_recovery import write_json
from pack_ram import P
from ios_images import digest

def search_failure(text):
    traces=re.findall(r"searchd\[(\d+):\d+\] \*\*\* Terminating app due to uncaught exception "
        r"'NSInvalidArgumentException', reason: '\*\*\* -\[NSURL initFileURLWithPath:\]: nil string parameter'\n"
        r"\*\*\* First throw call stack:\n\((0x[0-9a-f]+(?: 0x[0-9a-f]+)+)\)",text)
    check(traces and len({stack for pid,stack in traces})==1 and
          len(set(pid for pid,stack in traces))==len(traces),'missing or different searchd trace')
    for pid,_ in traces:
        check(text.count('com.apple.searchd ['+pid+']) <Notice>: exited due to SIGABRT')==1,
              'missing matching searchd termination')
    addr=[int(x,16) for x in traces[0][1].split()]
    root=T/'symbolicated'
    def framework(name,private=False):
        return root/'System/Library'/('PrivateFrameworks' if private else 'Frameworks')/(name+'.framework')/name
    cf=symbol_table(framework('CoreFoundation'));objc=symbol_table(root/'usr/lib/libobjc.A.dylib')
    ns=symbol_table(framework('Foundation'));spot=symbol_table(framework('SpotlightServices',True))
    slide=addr[0]-cf['___exceptionPreprocess']-160
    check(slide>=0 and not slide%16384 and addr[1]-slide==objc['_objc_exception_throw']+56 and
          addr[3]-slide==ns['+[NSURL(NSURL) fileURLWithPath:]']+28,'unverified cache slide')
    methods=[('-[SSCoreMLInterface initSpecificModel:error:]',120),
        ('-[PRSModelManager loadCannedModelWithType:error:]',308),('-[PRSModelManager loadCannedModels]',44),
        ('-[PRSModelManager updateModelsAccordingToHierarchy:updateEnabled:disablePendingUpdates:]',196),
        ('___23-[PRSModelManager init]_block_invoke',60)]
    check([a-slide for a in addr[4:9]]==[spot[key]+off for key,off in methods],'different Spotlight stack')
    return dict(aborts=len(traces),matching_exception_stacks=True,subsystem='SpotlightServices',
            exception='NSInvalidArgumentException',nil_file_path=True,methods=[k for k,_ in methods])

def analyze(text):
    check(text.count(END)==1 and text.count(BEGIN)==3 and 'panic(cpu' not in text,
          'requires a complete interactive log')
    life=workers(text.split(END)[0])
    section=text.split(BEGIN+'3',1)[1].split(END)[0]
    ui=events(section)
    state=lifetime(ui)
    start,end=ui[0]['us'],ui[-1]['us']
    check(0<section.index('p1camui: ready')<section.index('p1camui: end')<section.index('stream: stop (')<
          section.index('worker-joined=1 id=4')<section.index('Terminating app due to uncaught')<
          section.index('p1camclock: close'),'different foreground, join or error order')
    check(len(life['prefetch'])==4 and life['workers'][-1]['session']==4 and
          section.count('raphael-camera: session=4 start=1,')==1,'unmatched final session')
    notices=search_failure(section)
    sources=[list(map(int,r)) for r in SOURCE.findall(section)]
    interrupted=[];inputs=sink(section,interrupted)
    count=life['prefetch'][-1]['pictures_at_stop']
    rate=callbacks(section,count)
    check(rate['callback_count_verified'] and rate['gap_statistics_verified'] and
          len(sources)==section.count('P1src:')==count==rate['callbacks']==len(inputs) and
          all(f[0]==i+1 and f[1]>0 for i,f in enumerate(sources)) and
          all(a[1]<b[1] and a[2]<b[2] for a,b in zip(sources,sources[1:])),'unverified output order')
    touches=[(int(k),int(f),int(t)) for k,f,t in TOUCH.findall(section)]
    held=set();downs=[]
    for k,f,t in touches:
        check((f in held)==(k!=1),'unexpected contact order')
        if k==1:held.add(f);downs.append(t)
        if k==3:held.remove(f)
    check(not held and downs and all(a[2]<b[2] for a,b in zip(touches,touches[1:])),
          'unclosed or unordered contacts')
    foreground=[v for v in inputs if start<=v[1]<end]
    post=[v for v in inputs if end<=v[1]]
    history=source_history(sources,foreground)
    swaps=[list(map(int,r)) for r in SWAP.findall(section) if start<=int(r[3])<end]
    display=intervals(swaps)
    check(display['ordered'] and history['current_advancing'] and post and
          len(foreground)+len(post)==len(inputs),'unverified foreground queue')
    return dict(scripted_control=False,foreground=state,screen=display,stream=rate,
        active_inputs=len(foreground),after_resign_inputs=len(post),active_history=history,
        contact_sequences=len(downs),in_foreground=sum(start<=x<end for x in downs),
        last_down_to_resign_ms=(end-max(x for x in downs if x<end))/1000,
        waits=interrupted,lifetime=life,searchd_after_camera_join=notices,
        scene_images=False,screen_pixels_measured=False,causal_attribution=False)

def collect():
    n=110
    doc=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    d=PRIVATE/'runs'/doc['run'];trial=P/f'out/validated/ios-{n}'
    check(doc['manual_return_verified'] and not doc['timer_configured'] and doc['returned_store']['desktop'] and
          doc['returned_store']['installed_slot_verified'] and not doc['camera_cycles']['all_cycles_verified']
          and not doc['camera_cycles']['saved_framebuffers'] and not doc['camera_cycles']['errors'] and
          digest(trial/'kernel.macho')==doc['kernel_sha256'] and
          digest(trial/'root-camcycle.apfs')==doc['root_sha256'],'unverified interactive inputs or return')
    chunks=list(sequences(sorted(d.glob('live-*.log'))))
    check(len(chunks)==1,'missing continuous trace')
    result=analyze(chunks[0].decode(errors='replace').replace('\r',''))
    result.update(trial=n,run=d.name,root=doc['root_sha256'],kernel=doc['kernel_sha256'])
    write_json(ROOT/f'evidence/p1/camera-interactive-{n}.json',result)
    print(n,result['contact_sequences'],result['in_foreground'],result['active_inputs'],
          result['active_history']['max_current_interval_ms'],result['searchd_after_camera_join']['aborts'])
    return result

if __name__=='__main__':collect()
