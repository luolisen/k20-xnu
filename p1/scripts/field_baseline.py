"""Replay pre-update camera, graphics, and network observations. No user content."""
import json,re,statistics
from pathlib import Path
from camera_cycles import callbacks,sequences,SENSOR_START
from snapshot import ROOT,PRIVATE,check
from store_recovery import write_json
import store_live

OBS=PRIVATE/'observations'
E=ROOT/'evidence/p1'
FULL='hakios-gl: more textures with IOSurfaces than there is room for'

def continuous(label):
    p=OBS/label
    files=sorted((p/'log').glob('live-*.log'),key=lambda f:int(f.stem[5:]))
    parts=list(sequences(files))
    check(len(parts)==1 and parts[0]==(p/'continuous-0.log').read_bytes(),'discontinuous live record '+label)
    return parts[0].decode('utf8','replace').replace('\r',''),len(parts[0])

def sample(v):
    if not v:return None
    return dict(n=len(v),median_ms=round(statistics.median(v),3),max_ms=max(v))

def cameras(t):
    rows=[]
    starts=list(SENSOR_START.finditer(t))
    for k,m in enumerate(starts):
        block=t[m.end():starts[k+1].start() if k+1<len(starts) else len(t)]
        s=re.search(r'stream: stop \((\d+) frames, (\d+) pictures given\)',block)
        if not s or int(s[2])==0:continue
        end=re.search(r'raphael-camera: session='+m[1]+r' end ok=1 stopped=1 cleanup=1 completed=(\d+) delivered=(\d+) elapsed=(\d+) ms',block)
        check(end and end.start()>s.start(),'unconfirmed sensor restore')
        block=block.split('Raphael stream stop complete:',1)[0]
        cb=callbacks(block,int(s[2]))
        check(cb['callback_count_verified'] and cb['gap_statistics_verified'],'missing paired timing samples')
        first=re.search(r'PrimaryScaler: the first picture given \((\d+x\d+ 420[fv])\)',block)
        # A reconfigured stream may have already announced its first buffer.
        sizes=sorted(set(re.findall(r'Raphael preview LSC cache: width=(\d+) height=(\d+)',block)))
        render=re.findall(r'Raphael delivery enter: frame=(\d+) output=(PrimaryScaler|StillImage) graph=1 pool=([0-9.]+) ms render=([0-9.]+) ms',block)
        phases=re.findall(r'Raphael frame timing: sequence=\d+ read=([\d.]+) stats=([\d.]+) control=([\d.]+) metadata=[\d.]+ lock-wait=[\d.]+ outputs=([\d.]+) total=([\d.]+) ms graph=1 delivered=\d+',block)
        rows.append(dict(session=int(m[1]),clean=True,first_output=first[1] if first else None,
                    cache_sizes=['x'.join(s) for s in sizes],video_recording_flag=bool(re.search(
                    r'VideoRecordingInProgress = [^\n]{1,128}value = true',block)),
                    preview_render_samples=sample([float(ms) for _,n,_,ms in render if n=='PrimaryScaler']),
                    still_render_ms=[float(ms) for _,n,_,ms in render if n=='StillImage'],
                    sampled_phases={n:sample([float(p[i]) for p in phases]) for i,n in enumerate(
                        ('read','statistics','control','outputs','total'))},**cb))
    return rows

def inspect(label,run):
    t,size=continuous(label)
    p=PRIVATE/'runs'/run
    if label.startswith('store'):
        r=store_live.summary(p)
        store_live.verify_start(r,int(label[5:])-1)
        store_live.clean_stop(r)
        check(r['generation']==5 and r['slot']==0,'wrong store generation')
    else:
        r=json.loads((E/('ios-'+label+'.json')).read_bytes())
        check(r['installed_source']['data']=='ram' and r['manual_return_verified'] and r['run']==run,
              'wrong nonpersistent run')
    final=(p/'kernel.log').read_bytes().decode('utf8','replace')
    # Use the final kernel buffer only for cumulative kernel counters. It can
    # replay older log lines, so never append it to the continuous observation.
    net=re.findall(r'net: en0 so far (\d+) frames sent \((\d+) bytes\), (\d+) received \((\d+) bytes\); dropped: (\d+) out, (\d+) in',final)
    gl=re.findall(r'hakios-gl: after (\d+) frames:[^\n]*?; (\d+) errors',t)
    ticks=[int(n) for n in re.findall(r'K20/P1 radio tick=(\d+) bt=-?\d+ en0=\d+ up=1 running=1 ipv4=1\b',t)]
    x=dict(run=run,continuous_bytes=size,table_rejections=t.count(FULL),
           generic_gl_peak_errors=max((int(v) for n,v in gl),default=None),
           firmware_crash_messages=t.lower().count('firmware crashed'),
           failed_transmission_messages=t.lower().count('failed to transmit packet'),
           ipv4_positive_ticks=len(set(ticks)),tcp_syn_sent_observed='t_state: SYN_SENT' in final,
           tcp_established_observed='t_state: ESTABLISHED' in final,
           net_last_cumulative=dict(zip(('sent','sent_bytes','received','received_bytes','dropped_tx','dropped_rx'),
                                      map(int,net[-1]))) if net else None)
    if label.startswith('store'):x.update(previews=cameras(t),hfsx_clean=True)
    return x

def main():
    rows={k:inspect(k,v) for k,v in [('113','20261220T050154Z'),('store77','20261220T053544Z'),('store79','20261220T054355Z')]}
    check(rows['113']['table_rejections']>0 and rows['store79']['table_rejections']>0,
          'missing cross-storage failure')
    check(all(len(rows[k]['previews'])==2 for k in ('store77','store79')),'incomplete preview pairs')
    write_json(E/'field-baseline-113.json',dict(observations=rows,
        source='exact unique overlaps of live logs; final kernel cumulative network counters separate',
        limitations=['Callback intervals describe preview delivery, not the saved movie timebase.',
                     'En0 address presence and TCP states do not establish application availability.',
                     'Texture refusals are per process context, not proof of which app submitted a tile.']))
    for key,item in rows.items():
        print(key,'rejections',item['table_rejections'],'previews',[(p['callback_fps'],p['still_render_ms'],
              p['video_recording_flag'],p['preview_render_samples']) for p in item.get('previews',[])])
if __name__=='__main__':main()
