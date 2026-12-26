"""Panel swaps while the rear preview is active, without any image capture.

The display driver stamps a whole-screen swap after scanout has advanced.
This says nothing about which layer changed or the optical scene.
"""
import math,re,statistics

SWAP=re.compile(r'^tl: v (\d+) ready (\d+) shown (\d+) done (\d+)\b',re.M)
TOUCH=re.compile(r'^tl: p ([123]) (\d+) \d+ \d+ at (\d+)\b',re.M)

def intervals(rows):
    if len(rows)<2:return dict(swaps=len(rows),ordered=False)
    check=all(ready<=shown<=done for _,ready,shown,done in rows)
    check=check and all(a[-1]<b[-1] for a,b in zip(rows,rows[1:]))
    if not check:return dict(swaps=len(rows),ordered=False)
    gaps=sorted(b[-1]-a[-1] for a,b in zip(rows,rows[1:]))
    return dict(swaps=len(rows),ordered=True,span_ms=round(sum(gaps)/1000,3),
        id_steps_skipped=sum(((a[0]+1)&0xffffffff)!=b[0] for a,b in zip(rows,rows[1:])),
        median_ms=round(statistics.median(gaps)/1000,3),p95_ms=gaps[math.ceil(len(gaps)*.95)-1]/1000,
        max_ms=gaps[-1]/1000,ge100_ms=sum(v>=100000 for v in gaps),
        ge250_ms=sum(v>=250000 for v in gaps),ge1000_ms=sum(v>=1000000 for v in gaps))

def scanout(block):
    first='PrimaryScaler: the first picture given'
    if first not in block:return None
    text=block.split(first,1)[1].split('asked to open prefs:root=DISPLAY:',1)[0].split('stream: stop (',1)[0]
    swaps=[tuple(map(int,t)) for t in SWAP.findall(text)]
    if not swaps:return None
    stats=intervals(swaps)
    stats['gestures']=[]
    chunks=re.split(r'^P1 gesture begin id=(\d+) fingers=([12])',text,flags=re.M)
    for i in range(1,len(chunks),3):
        token,count,part=chunks[i:i+3]
        span=part.split(f'P1 gesture end id={token} sent=1',1)
        if len(span)!=2:continue
        events=[tuple(map(int,t)) for t in TOUCH.findall(span[0])]
        down=[t for kind,finger,t in events if kind==1]
        up=[t for kind,finger,t in events if kind==3]
        ok=len(down)==len(up)==int(count) and max(down)<min(up)
        row=dict(id=int(token),down=len(down),up=len(up),complete=ok)
        if ok:
            row['duration_ms']=(max(up)-min(down))/1000
            # Ignore frames that were already ready before the gesture.
            for name,at in [('down',min(down)),('up',max(up))]:
                next_swap=next((done for _,ready,shown,done in swaps if at<=ready<=shown<=done),None)
                row['first_swap_after_'+name+'_ms']=(next_swap-at)/1000 if next_swap is not None else None
        stats['gestures'].append(row)
    return stats
