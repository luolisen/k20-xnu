"""Correlate real Camera foreground windows with the interrupted gesture run.

Read only the continuous live trace. Whole-screen swaps bound log order, not
the actual exposure time or pixels. One foreground can contain a format change.
"""
from pathlib import Path
import hashlib,json,re
from camera_cycles import sequences,callbacks
from camera_lifetime import events,DONE
from camera_scanout import SWAP,TOUCH,intervals
from camera_stop import StopGuard
from store_camera import runtime
from snapshot import ROOT,PRIVATE,check
from store_recovery import write_json
from pack_ram import P
from ios_images import digest

SCENE=re.compile(r'\[TouchEvents\] new scene host settings: contextID:([0-9A-F]+) '
                 r'<sceneID:com.apple.camera-default> (unspecified -> foreground|foreground -> inactive)\b')
FIRST=re.compile(r'PrimaryScaler: the first picture given \((\d+)x(\d+) (420[fv])\)')
SWITCH='$ /redwood/bin/battery_test open prefs:root=DISPLAY'
CHANGED='battery_test: SpringBoard was asked to open prefs:root=DISPLAY: it does'
CANCEL='P1 gesture sequence sent=0'
STOP='hakios: camera: stream: stop ('
def windows(t):
    scenes=list(SCENE.finditer(t))
    check(scenes and not len(scenes)%2,'incomplete camera scene')
    result=[]
    for a,b in zip(scenes[::2],scenes[1::2]):
        check(a[1]==b[1] and a[2]=='unspecified -> foreground' and b[2]=='foreground -> inactive',
              'incorrect foreground pair')
        result.append((a.start(),b.start()))
    return result

def span(t):
    rows=[tuple(map(int,v)) for v in SWAP.findall(t)]
    s=intervals(rows)
    check(s['ordered'] and not s['id_steps_skipped'],'missing or unordered whole-screen swaps')
    return s

def bounds(t,a,b):
    check(a<b,'reversed transition')
    rows=[(m.start(),int(m[4])) for m in SWAP.finditer(t)]
    def bracket(i):
        left=[x for p,x in rows if p<i]
        right=[x for p,x in rows if p>i]
        check(left and right,'missing display bracket')
        return left[-1],right[0]
    x,y=bracket(a);u,v=bracket(b)
    check(x<=y<=u<=v,'overlapping display brackets')
    return dict(min_ms=(u-y)/1000,max_ms=(v-x)/1000)

def analyze(t):
    track=events(t); fg=windows(t)
    check(len(fg)==5 and len(track['workers'])==7 and len(track['prefetch'])==7 and
          t.count('raphael-af: end parked=1 power/pin-restore=1')==7 and
          'panic(cpu' not in t and not runtime(t)['fault'],'missing clean sessions')
    check(t.count(CANCEL)==1 and t.count(SWITCH)==1 and t.count(CHANGED)==1 and
          t.count('$ /redwood/bin/battery_test open camera://')==1 and
          t.count('P1 gesture sequence sent=')==1 and
          re.findall(r'^P1 gesture end id=(\d+) sent=1$',t,re.M)==['1','8'] and
          'P1 gesture gate preview=0' in t,'unexpected action sequence')
    first=list(FIRST.finditer(t))
    check(len(first)==t.count('PrimaryScaler: the first picture given')==6,'unexpected preview count')
    previews=[];previous=0;starts={};stops={}
    for w,p,m in zip(track['workers'],track['prefetch'],DONE.finditer(t)):
        s=w['session'];block=t[previous:m.end()]
        check(s==w['worker']==p['worker']==p['session'] and block.count(STOP)==1 and
              block.count('raphael-af: end parked=1 power/pin-restore=1')==1,'incorrect close')
        stops[s]=previous+block.index(STOP)
        if s==1:
            check(not FIRST.search(block) and p['pictures_at_stop']==0,'prewarm published preview')
        else:
            picture=first[s-2];starts[s]=picture.start()
            check(previous<starts[s]<stops[s] and len(FIRST.findall(block))==1,'misassigned first callback')
            shown=[(i,b) for i,(a,b) in enumerate(fg,1) if a<starts[s]<b]
            check(len(shown)==1,'preview outside foreground')
            window,end=shown[0]
            rate=callbacks(block,p['pictures_at_stop'])
            check(rate.get('callback_count_verified') and rate.get('gap_statistics_verified'),
                  'invalid measured callback counters')
            view=t[starts[s]:min(stops[s],end)]
            swaps=span(view)
            post=t[end:stops[s]] if end<stops[s] else ''
            previews.append(dict(session=s,foreground=window,width=int(picture[1]),height=int(picture[2]),
                format=picture[3],preview_to_inactive_or_stop=swaps,downs=sum(k=='1' for k,_,_ in TOUCH.findall(view)),
                inactive_to_stop=span(post) if len(SWAP.findall(post))>1 else None,**rate))
        previous=m.end()
    check([x['foreground'] for x in previews]==[1,2,3,4,5,5],'unexpected preview grouping')
    check(fg[0][1]<stops[2]<t.index('P1 gesture gate preview=0')<t.index(CANCEL)<fg[1][0]<
        starts[3]<t.index(SWITCH)<stops[3]<t.index(CHANGED)<fg[1][1]<
        t.index('argv[1] = K20-P1-gesture-done')<fg[2][0],'different intervention order')
    check(previews[-2]['format']=='420f' and previews[-1]['format']=='420v' and
          'stream: the graph starts the stream (format 1)' in t[stops[6]:starts[7]],
          'missing same-foreground format change')
    return dict(foreground_episodes=len(fg),previews=previews,workers=track,
        automated_taps_completed=2,gesture_aborted=True,settings_request_after_abort=True,
        settings_request_during_reopen=True,reopen_first_output_to_settings_command=bounds(t,starts[3],t.index(SWITCH)),
        format_change_stop_to_first=bounds(t,stops[6],starts[7]),display_during_format_change=span(t[stops[6]:starts[7]]),
        checked_callbacks=sum(v['callbacks'] for v in previews),max_callback_gap_ms=max(v['max_gap_ms'] for v in previews),
        ge250_callbacks=sum(v['gaps_ge250_ms'] for v in previews),
        measured_camera_pixels=False,main_queue_instrumented=False,freeze_cause_established=False)

def collect():
    doc=json.loads((ROOT/'evidence/p1/ios-112.json').read_bytes())
    d=PRIVATE/'runs'/doc['run'];trial=P/'out/validated/ios-112'
    check(doc['manual_return_verified'] and doc['returned_store']['installed_slot_verified'] and
          doc['returned_store']['desktop'] and not doc['timer_configured'] and not doc['screens_received']
          and not doc['kernel_panic_in_received_log'] and not doc['camera_gestures']['all_gestures_sent'] and
          digest(trial/'root-camgesture.apfs')==doc['root_sha256'] and digest(trial/'kernel.macho')==doc['kernel_sha256'],
          'unexpected 112 inputs or exit')
    fs=sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:]))
    chunks=list(sequences(fs))
    check(len(chunks)==1,'incomplete live log')
    report=analyze(chunks[0].decode(errors='replace').replace('\r',''))
    check(sorted((q['id'],q['delivered']) for q in doc['camera_sessions'])==
           [(w['session'],w['reads']) for w in report['workers']['prefetch']],'device and host counters differ')
    g=StopGuard()
    for f in fs:ready=g.ready(f.read_bytes(),f.stat().st_mtime)
    check(ready and not g.busy and not g.contacts,'not idle at stop')
    report.update(trial=112,run=d.name,live_sha256=hashlib.sha256(chunks[0]).hexdigest(),
                  inputs=dict(root=doc['root_sha256'],kernel=doc['kernel_sha256']),idle_at_stop=True)
    write_json(ROOT/'evidence/p1/camera-overlap-112.json',report)
    print(report['checked_callbacks'],report['max_callback_gap_ms'],report['reopen_first_output_to_settings_command'],
          report['format_change_stop_to_first'],report['display_during_format_change'])
    return report
if __name__=='__main__':collect()
