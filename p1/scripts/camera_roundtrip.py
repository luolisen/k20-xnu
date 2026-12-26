"""Reconcile recording, native file index and independently decoded video.
No pixels, filenames or audio contents enter the report.
"""
import argparse,hashlib,json,re
import camera_drain as drain,camera_trap as trap,camera_save as save
from snapshot import ROOT,check
from store_recovery import write_json
DECODE=re.compile(r'^P1decode: frames=(\d+) expected=(\d+) width=(\d+) height=(\d+) span_us=(-?\d+) bad=(\d+) complete=([01]) stable=([01]) error=(-?\d+) ok=([01])$',re.M)
CLOSED=re.compile(r'^P1avc: closed frames=([1-9]\d*) total_us=(\d+) peak_us=(\d+)$',re.M)
def inspect(t):
    s=save.parse(t);c=drain.compressor(t);m=s['movie'] or {}
    d=save.rows(t,DECODE,'frames expected width height span_us bad complete stable error ok')
    enc=save.rows(t,CLOSED,'frames total_us peak_us')
    images=[x for x in c['input'] if x['image']]
    files=s['file_snapshots'];tracks=s['tracks'];tm=s['observed_timing']
    use=[v for v in s['graph'] if v['shown'] and v['mode']==1 and v['front']+v['back']==1]
    cameras=sorted(set('front' if v['front'] else 'rear' for v in use))
    r=dict(decoder=d,encoders=enc,observed_timing=tm,incidents=s['incidents'],video=m,
           video_sensors=cameras,graph_mirror=sorted(set(v['mirror'] for v in use)),format_errors=c['errors'],
           property_refusals=re.findall(r'^P1avc: property=([\w.-]+) status=-12900$',t,re.M),
           audio_content_verified=False,video_decode_verified=False,frame_counts_match=False,
           fast_preview_observed=False,automated_recording_verified=False)
    if len(d)!=1 or not files or not tracks or len(enc)!=1 or not c['totals']:return r
    e=enc[0];v=d[0];f=files[-1];x=tracks[-1];z=c['totals'][-1]
    r.update(final_bytes=f['movie_bytes'],final_duration_ms=f['duration_ms'],track_samples=x['audio_samples'],
             average_encode_us=round(e['total_us']/e['frames'],1))
    r['frame_counts_match']=bool(c['trace_complete'] and z['input']==z['returned'] and
        1<e['frames']==z['images']==z['vide']==z['payload']==f['frames']==x['video_samples']==v['frames']==v['expected']
        and images and all(a['format']=='34323076' and a['width']==v['width'] and a['height']==v['height'] for a in images))
    r['video_decode_verified']=bool(s['files_valid'] and t.count('P1decode:')==1 and v['complete']==v['stable']==v['ok']==1 and
        not v['error'] and not v['bad'] and v['width'] and v['height'] and
        1<v['frames']==v['expected']==f['frames'] and 0<v['span_us']<(f['duration_ms']+1)*1000 and
        m.get('format')=='avc' and m['indexed_single_movie'] and x['scale']>0 and
        x['duration']*1000//x['scale']==f['duration_ms'] and x['us']==f['us'] and
        s['ended'] and t.index('P1decode:')<t.index('argv[1] = K20-P1-front-complete'))
    r['fast_preview_observed']=bool(0<tm.get('well_ms',0)<=500 and tm.get('viewfinder_absent_after_tap'))
    r['automated_recording_verified']=bool(r['frame_counts_match'] and r['video_decode_verified'] and
        r['fast_preview_observed'] and len(cameras)==1 and m['recording_confirmed'] and
        not s['camera_user_input'] and not any(s['incidents'].values()) and not s['abi_refused'] and
        t.count('P1avc: registered status=0')==1 and 'P1drain: timeout' not in t)
    return r
def collect(n):
    src=json.loads((ROOT/f'evidence/p1/camera-save-{n}.json').read_bytes())
    parts=trap.read(src['run'])
    check(src['trial']==n and src['span_sha256']==[hashlib.sha256(b).hexdigest() for b in parts],
          'different capture history')
    rows=[inspect(b.decode(errors='replace').replace('\r','')) for b in parts]
    verified=len(parts)==1 and rows[0]['automated_recording_verified'] and not src['trap_summary']['unique']
    if verified and rows[0]['video_sensors']==['front']:verified=src['mechanical_pairs']
    doc={k:src[k] for k in ('trial','run','kernel_sha256','root_sha256','span_sha256','trap_summary')}
    doc.update(verified=verified,intervals=rows,limits=['Only the single temporary camera MOV is decoded.',
        'Audio track sample counts do not establish microphone activity. The display and physical orientation were not inspected.',
        'Compression property errors are reported separately from payload and decoder results.'])
    write_json(ROOT/f'evidence/p1/camera-roundtrip-{n}.json',doc)
    return doc
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('trial',type=int)
    r=collect(ap.parse_args().trial)
    print(r['trial'],r['verified'],[(v['video_sensors'],v['decoder'],v['property_refusals']) for v in r['intervals']])
