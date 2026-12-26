"""Verify a Metal -> private IOSurface -> GLES transfer in two processes."""
import re,statistics
from snapshot import check
import gl_refresh

START='$ /redwood/bin/hello_dyn P1-Metal-return'
ORDER=['/redwood/bin/m2vtest interop '+v for v in ('g7','refresh')]
END='$ /redwood/bin/hello_dyn P1-Cross-return'
KEYS='group frame checked badY badUV badA advanced wait_us'
HEAD='published identity queue'
EVENTS='commits completed errors missing setup runtime code'

def read(line,names):
    match=re.fullmatch('P1cross: '+' '.join(k+r'=(\d+)' for k in names.split()),line)
    check(match,'interrupted or missing Metal write')
    return dict(zip(names.split(),map(int,match.groups()),strict=True))

def parse(text):
    if not any(k in text for k in [END,'P1cross:','P1reuse:','m2vtest interop']):return {}
    check(text.count(START)==text.count(END)==1 and text.index(START)<text.index(END)
          and text.count('P1cross:')==36 and text.count('P1reuse:')==60 and
          text.count('m2vtest interop')==2,'incomplete Metal/GL comparison')
    t=text.split(START,1)[1]
    data=gl_refresh.comparison(t,ORDER,END,gpu=True)
    window=t.split(END,1)[0]
    check(window.count('P1cross:')==36 and window.count('P1reuse:')==60,'extra interop output')
    runs=window.split('$ '+ORDER[0],1)[1].split('$ '+ORDER[1])
    for version,part in zip(('g7','refresh'),runs,strict=True):
        # Check that each independent readback is immediately followed in
        # measurement order by the same consumer frame. Interleaved unrelated
        # system diagnostics carry no weight.
        lines=[x for x in part.splitlines() if 'P1reuse:' in x or 'P1cross:' in x]
        check(len(lines)==48,'missing interop records')
        header=read(lines.pop(0),HEAD)
        check(header==dict(published=1,identity=1,queue=1),'wrong producer')
        check(lines.pop(0).startswith('P1reuse: begin '),'invalid consumer start')
        frames=[]
        for g,group in enumerate(data[version]['groups']):
            layout=group['layout']
            check(lines and lines.pop(0).startswith(f'P1reuse: group={g} w='),'missing layout')
            for f in group['frames']:
                step=f['frame']
                if not f['locked']:
                    row=read(lines.pop(0),KEYS)
                    size=layout['w']*layout['h']*3//2+33*31
                    check(row['group']==g and row['frame']==step and row['checked']==size and
                          row['wait_us']>0 and row['advanced']==f['seed'] and
                          not any(row[k] for k in ('badY','badUV','badA')),'Metal producer mismatch')
                    frames.append(row)
                check(lines and lines.pop(0).startswith(f'P1reuse: group={g} frame={step} '),
                      'out of order GL consumer')
        check(len(lines)==2 and lines.pop(0)=='P1reuse: end build='+version,'invalid consumer exit')
        events=read(lines.pop(),EVENTS)
        check(events['commits']==events['completed']==len(frames)==16 and
              not any(events[k] for k in ('errors','missing','code')),'missing or failed Metal commands')
        data[version]['metal']=dict(identity=header,frames=frames,events=events,
            unchanged=sum(not f['advanced'] for f in frames),checked_bytes=sum(f['checked'] for f in frames),
            median_wait_us=statistics.median(f['wait_us'] for f in frames))
    return dict(interop=dict(**data,scope='MTLBlitCommandEncoder writes both video planes and glyph mask. All active bytes checked under read-only locks. GLES samples four channels at the final texel. Desktop, Camera and Photos are outside this test.'))
