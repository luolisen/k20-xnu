"""Reconcile the 20F66 function list with device-side pipeline creation."""
import math,re,struct
from snapshot import check

def _half(value):
    return struct.unpack('<e',struct.pack('<e',value))[0]

def _reference(w,h,j,x,y,channel,axis):
    """Use independent scalar taps at the reported peak, in half precision."""
    taps=(1,6,15,20,15,6,1)
    def row(v):
        def texel(u):
            return _half((((u+3*j)%7)/7,((v+j)%5)/5,int(u==w//2+j and v==h//2-j),1)[channel])
        return _half(sum(t*texel(min(w-1,max(0,x+d))) for d,t in enumerate(taps,-3))/64)
    if axis==1:return row(y)
    return _half(sum(t*row(min(h-1,max(0,y+d))) for d,t in enumerate(taps,-3))/64)

def taps(text,cases):
    if 'P1tap:' not in text:return {}
    from gnss_device import records
    fields='half width height round pass x y c got expected local local_ppm bad invalid'.split()
    points=records(text,'P1tap')
    result=[]
    for case in cases:
        for frame in case['rounds']:
            pair=[]
            for axis in (1,2):
                check(points,'missing blur attachment')
                x=points.pop(0)
                check(list(x)==fields and x['pass']==axis and
                      all(x[k]==frame[k] for k in ('half','width','height','round')) and
                      0<=x['x']<x['width'] and 0<=x['y']<x['height'] and 0<=x['c']<4 and
                      0<=x['bad'] and 0<=x['invalid'] and x['bad']+x['invalid']<=frame['values']//2 and
                      0<=x['local_ppm']<=10**9 and all(0<=x[k]<65536 for k in ('got','expected','local')),
                      'invalid blur attachment record')
                got,ref,local=struct.unpack('<eee',struct.pack('<HHH',x['got'],x['expected'],x['local']))
                check(ref==_reference(x['width'],x['height'],x['round']-1,x['x'],x['y'],x['c'],axis)
                      and (axis==2 or x['expected']==x['local']),'CPU reference mismatch')
                delta=abs(got-ref)
                peak=int(min(delta,1000)*1e6+.5) if math.isfinite(got) else 0
                check((math.isfinite(got) or x['invalid']) and
                      bool(x['bad'])==(math.isfinite(got) and delta>0.003) and
                      (axis!=1 or x['local_ppm']==peak) and
                      (not math.isfinite(got-local) or
                       int(min(abs(got-local),1000)*1e6+.5)<=x['local_ppm']+1),
                      'inconsistent attachment peak')
                pair.append(dict(**x,peak_ppm=peak,got_value=got if math.isfinite(got) else None,
                                 expected_value=ref,local_value=local if math.isfinite(local) else None))
            check(abs(max(v['peak_ppm'] for v in pair)-frame['peak_ppm'])<=1 and
                  all(sum(v[k] for v in pair)==frame[k] for k in ('bad','invalid')),'inconsistent blur pair')
            result.extend(pair)
    check(not points,'extra blur attachment')
    return dict(per_pass=result)

def blur(text,recipes):
    """Validate both attachment readbacks, including a clipped non-power-of-two case."""
    if 'P1blur:' not in text:return {}
    fields='half width height round values bad invalid peak_ppm hash wait_us builds misses driver'.split()
    endings='half width height finished stage'.split()
    lines=re.findall(r'^P1blur: (.*)$',text,re.M)
    check(recipes and lines and len(lines)==text.count('P1blur:'),'broken blur capture')
    def decode(s,keys):
        match=re.fullmatch(' '.join(k+'=([0-9]+)' for k in keys),s)
        check(match,'unexpected blur fields')
        return dict(zip(keys,map(int,match.groups()),strict=True))
    totals=decode(lines.pop(),['attempted','correct'])
    cases=[]
    for half,mode in enumerate(('lpf','lph')):
        if 'downsample_blur_vert_'+mode in recipes['blur']['failed']:continue
        for width,height in ((32,24),(123,65)):
            results=[]
            while lines and ' round=' in lines[0]:
                r=decode(lines.pop(0),fields)
                check((r['half'],r['width'],r['height'])==(half,width,height) and
                      r['round']==len(results)+1<=6 and r['values']==8*width*height and
                      r['bad']+r['invalid']<=r['values'] and r['wait_us']>0 and
                      r['hash']<2**32 and r['peak_ppm']<=10**9 and
                      ((r['peak_ppm']>=3000) if r['bad'] else (r['peak_ppm']<=3000)) and
                      all(r[k]<2**63 for k in ('builds','misses','driver')),'invalid blur samples')
                check(not any(x['bad'] or x['invalid'] for x in results),'continued after wrong output')
                results.append(r)
            check(lines,'missing blur terminal record')
            end=decode(lines.pop(0),endings)
            success=sum(not (r['bad'] or r['invalid']) for r in results)
            stage=end['stage']
            check((end['half'],end['width'],end['height'])==(half,width,height) and
                  end['finished']==success and 0<=stage<=7 and
                  (stage==0)==(success==6) and (stage==7)==(success<len(results)) and
                  (stage!=1 or not results),'inconsistent blur terminal record')
            check(len({r['hash'] for r in results[:success]})==success,'repeated output for changing input')
            cases.append(dict(precision=mode,width=width,height=height,passed=stage==0,
                              failure_stage=stage or None,rounds=results))
            if stage:break
    complete=sum(r['passed'] for r in cases)
    check(not lines and totals==dict(attempted=len(cases),correct=complete) and
          text.count('P1blur-error:')==len(cases)-complete,'inconsistent blur total')
    rows=[v for item in cases for v in item['rounds']]
    extra={}
    if 'P1mesh:' in text:
        from gnss_device import records
        mesh=records(text,'P1mesh')
        check(mesh==[dict(half=int(c['precision']=='lph'),width=c['width'],height=c['height'],vertices=3)
                     for c in cases],'wrong blur workload geometry')
        extra['mesh']=mesh
    return dict(blur_readback=dict(cases=cases,all_passed=complete==4,**extra,**taps(text,cases),
        **totals,draws_checked=2*len(rows),values_checked=sum(r['values'] for r in rows),
        worst_ppm=max((r['peak_ppm'] for r in rows),default=None),
        wrong=sum(r['bad']+r['invalid'] for r in rows),limit_ppm=3000,
        scope='20F66 two-pass separable blur on synthetic RGBA16Float textures, compared to CPU taps after each pass.'))

def census(text):
    if 'P1qc:' not in text:return {}
    all_names=re.findall(r'^fn (\w+) Ok\((Vertex|Fragment|Kernel)\)$',text,re.M)
    types=dict(all_names)
    check(len(all_names)==len(types)==141,'missing or duplicate shader name')
    pairs={}
    for name,kind in types.items():
        if kind=='Vertex':
            other=name.replace('_vert','_frag',1)
            if types.get(other)=='Fragment':pairs[name]=other
    compute={k for k,v in all_names if v=='Kernel' and not k.startswith('tile_downsample_')}
    tile={k for k,v in all_names if v=='Kernel' and k.startswith('tile_downsample_')}
    blur={'downsample_blur_vert_'+p:'narrow_blur_7_frag_'+p for p in ('lpf','lph')}
    check(len(pairs)==21 and len(compute)==3 and tile=={'tile_downsample_'+str(i) for i in (1,2,4,8)}
          and all(types.get(v)=='Vertex' and types.get(f)=='Fragment' for v,f in blur.items()),'unexpected 20F66 stages')
    jobs={'compute':compute,'tile':tile,'render':set(pairs),'blur':set(blur)}
    rows={k:{} for k in jobs}
    lines=re.findall(r'^P1qc: (.*)$',text,re.M)
    check(len(lines)==sum(map(len,jobs.values()))+2 and text.count('P1qc:')==len(lines),'broken pipeline census')
    for s in lines[:-2]:
        r=re.fullmatch(r'kind=(tile|compute) name=(\w+) ok=([01])',s)
        if r:kind,name,ok=r.groups()
        else:
            r=re.fullmatch(r'kind=(render|blur) vertex=(\w+) fragment=(\w+) valid=1 stride=(\d+) colors=(\d+) ok=([01])',s)
            check(r,'invalid render recipe')
            kind,name,fs,stride,colors,ok=r.groups()
            check(fs==(pairs if kind=='render' else blur).get(name) and int(stride)==(64 if kind=='render' else 40)
                  and int(colors)==(3 if name.startswith('path_blit_') else 1),'mismatched color attachments or vertex layout')
        check(name in jobs[kind] and name not in rows[kind],'unexpected pipeline')
        rows[kind][name]=int(ok)
    totals={k:dict(passed=sum(v.values()),attempted=len(v),failed=sorted(s for s,ok in v.items() if not ok))
            for k,v in rows.items()}
    failed=sum(len(x['failed']) for x in totals.values())
    code=3 if failed else 0
    expected='functions=141'+''.join(' %s=%d/%d'%(k,sum(rows[k].values()),len(jobs[k])) for k in jobs)
    check(lines[-2:]==[expected,'closed=1 result=%d'%code] and text.count('P1qc-error:')==failed,
          'inconsistent recipe result')
    return dict(recipes=dict(**totals,functions=141,all_created=not failed,result=code,
                scope='Pipeline creation only. Tile functions and ordinary compute functions use different descriptors.'))

def baseline(text):
    """The independent bare-descriptor probe stays visible, even after a successful retry."""
    if not re.search('^fn .* Ok\\(',text,re.M):return {}
    names=re.findall(r'^fn (\w+) Ok\((\w+)\)$',text,re.M)
    check(len(names)==len(dict(names))==141,'shader list incomplete')
    missing=re.findall(r'^pair (\w+) (\w+): Compile\(InvalidDescriptor\((VertexAttribute|ColorAttachment) .*$',text,re.M)
    tile=re.findall(r'^kernel (\w+): Compile\(NeedsInput\(TileAttachments\)\)$',text,re.M)
    check(all(dict(names).get(n)=='Kernel' for n in tile) and
          all(dict(names).get(a)=='Vertex' and dict(names).get(b)=='Fragment' for a,b,_ in missing)
          and len(set(tile))==len(tile) and len(set(missing))==len(missing),'invalid missing inputs')
    return dict(bare_descriptors=dict(tile=sorted(tile),vertex=sorted(v for v,f,k in missing if k=='VertexAttribute'),
        color=sorted(v for v,f,k in missing if k=='ColorAttachment')))
