"""Compare real 20F66 audio input clocks with the SM8150 underflow signature.
Uses sample metadata only. Never treats a container track as mic evidence.
"""
import argparse,collections,json,re
from fractions import Fraction
from snapshot import ROOT,check
from store_recovery import write_json
import camera_trap as trap,camera_drain as drain

def wrap(ticks,rate,numer,denom):
    """Unsigned tick delta, CoreAudio host->ns, CMTime round, 32-bit field."""
    check(ticks<0 and rate>0 and numer>0 and denom>0,'invalid overlap')
    ns=((ticks%(1<<64))*numer//denom)%(1<<64)
    frames=Fraction(ns*rate,1_000_000_000)
    return int(frames+Fraction(1,2))%(1<<32)
def characterize(t,rows):
    pulled=[s for s in rows if s['node']=='audio' and s['media']=='soun' and s['codec']=='lpcm']
    clocks=[tuple(map(int,row)) for row in re.findall(
        r'^P1aclock: source fill disabled=([01]) previous=([01]) tb=(\d+)/(\d+)$',t,re.M)]
    result=dict(source_starts=len(clocks),clock_enabled=bool(clocks and all(k==1 and d and n*12==625*d
        for k,v,n,d in clocks) and 'P1aclock: refused' not in t),
        timebases=sorted(set(f'{n}/{d}' for k,v,n,d in clocks)),observed_pcm=len(pulled),
        marker_count=t.count('P1aclock:'),refused='P1aclock: refused' in t)
    if not pulled:return result
    rates={s['rate_hz'] for s in pulled}
    complete=all(s['samples']>0 and s['duration'][:2]==[s['samples'],s['rate_hz']] and
        s['pts'][1]==s['rate_hz'] and s['pts_us'] is not None and s['duration_us'] is not None for s in pulled)
    result.update(sample_rates=sorted(rates),time_fields_consistent=complete)
    if not complete or len(rates)!=1 or not min(rates):return result
    rate=min(rates)
    pairs=[(x,y) for x,y in zip(pulled,pulled[1:]) if y['n']==x['n']+1 and y['at_us']>x['at_us']]
    end=lambda s:s['pts'][0]+s['samples']
    overlaps=[end(x)-y['pts'][0] for x,y in pairs]
    advances=[end(y)-end(x) for x,y in pairs]
    expected=[wrap(delta,rate,625,12) for delta in (-1,-87)]
    result.update(adjacent=len(pairs),negative_pts=sum(s['pts'][0]<0 for s in pulled),
        maximum_samples=max(s['samples'] for s in pulled),maximum_ms=round(max(s['duration_us'] for s in pulled)/1000,6),
        advances=dict(sorted(collections.Counter(advances).items())),overlap_samples=dict(sorted(collections.Counter(overlaps).items())),
        signature_examples=expected,signature_hits=sum(any(abs(v-k)<=1 for k in expected) for v in overlaps),
        span_ms=round((end(pulled[-1])-pulled[0]['pts'][0])*1000/rate,3))
    return result
def collect(n):
    save=json.loads((ROOT/f'evidence/p1/camera-save-{n}.json').read_bytes())
    source=drain.collect(n)
    blocks=trap.read(source['run'])
    check(source['span_sha256']==save['span_sha256'] and len(source['intervals'])==len(blocks),'different camera histories')
    reports=[]
    for b,r,o in zip(blocks,source['intervals'],save['observations'],strict=True):
        check(r['timing']['pcm_headers_complete'],'unparsed or ambiguous PCM timing line')
        t=b.decode(errors='replace').replace('\r','')
        d=characterize(t,r['timing']['samples'])
        d.update(unparsed_movie_headers=r['timing']['unparsed'],
            audio_device_open=r['polls_with_mic_open'],audio_device_missing=r['polls_with_mic_missing'],
            media_exit=o['incidents']['media'],trap=o['incidents']['traps'],recorded=o['observed_timing'].get('recording_observed',False),
            well_ms=o['observed_timing'].get('well_ms'),kept_finder=bool(r['retained_viewfinder']),
            graph_timeouts=sum(g['timeout'] for g in r['stops']),movie=o['movie'])
        reports.append(d)
    doc=dict(trial=n,run=source['run'],root_sha256=source['root_sha256'],kernel_sha256=source['kernel_sha256'],
        span_sha256=source['span_sha256'],observations=reports,
        limits=['Only a bounded subset of buffer headers was observed. Timestamp comparisons use consecutive callbacks.',
            'The negative tick values illustrate the 19.2 MHz wrap signature. Native raw clock differences were not recorded.',
            'File indexing and audio packets do not establish successful playback or a physical microphone signal.'])
    write_json(ROOT/f'evidence/p1/camera-clock-{n}.json',doc)
    return doc
if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('n',type=int)
    for s in collect(a.parse_args().n)['observations']:
        print('clock',s['clock_enabled'],'PCM',s['observed_pcm'],'max frames',s.get('maximum_samples'),
              'negative',s.get('negative_pts'),'signature',s.get('signature_hits'),'timeouts',s['graph_timeouts'],'movie',s['movie'])
