"""Compare two observed AF timelines using the same input protocol.

The scenes need not match. Only the ROI, commanded positions, timing and
completion protocol are evaluated. Do not infer visual or optical quality.
"""
import argparse,json,statistics
from snapshot import ROOT,PRIVATE,check
from store_recovery import write_json
from pack_ram import P
from ios_images import digest
from camera_gestures import evidence

def read(n):
    check(1<=n<=999,'invalid sequence')
    doc=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    d=PRIVATE/'runs'/doc['run'];trial=P/f'out/validated/ios-{n}'
    args=(trial/'trial-args').read_text().splitlines()
    check(args[0]=='camgesture' and args[1]=='--installed' and '--profile' in args and 'perf' in args and
          digest(trial/'root-camgesture.apfs')==doc['root_sha256'] and
          digest(trial/'kernel.macho')==doc['kernel_sha256'] and doc['manual_return_verified'] and
          doc['returned_store']['installed_slot_verified'] and not doc['timer_configured'] and
          not doc['kernel_panic_in_received_log'] and doc['gl']['errors']==0,'unverified AF input')
    cam=evidence(d)
    check(cam==doc['camera_gestures'] and cam['closed'] and cam['done'] and not cam['errors'] and
          not cam['saved_framebuffers'] and cam['focus_roundtrip'] and cam['zoom_in_and_back'] and
          cam['resampled_rows_match'] and cam['callback_count_verified'] and cam['gap_statistics_verified']
          and cam['scanout']['ordered'] and 'burst_focus' not in cam and len(cam['focus_taps'])==7,'incomplete AF run')
    return doc,cam,args[3:]

def compare(a,b):
    old,baseline,before=read(a);new,candidate,after=read(b)
    check(before==after and old['kernel_sha256']==new['kernel_sha256'] and
          baseline['gestures_sent']==candidate['gestures_sent'],'different profiles')
    rows=[]
    for left,right in zip(baseline['focus_taps'],candidate['focus_taps']):
        track=right.get('pipeline')
        check(track and track['verified'] and not left.get('pipeline') and left['id']==right['id'] and
              left['rect_matches_zoom'] and right['rect_matches_zoom'] and
              left['device_rects']==right['device_rects'] and left['window_xywh']==right['window_xywh']
              and left['zoom']==right['zoom'],'different window, missing motion or invalid pipeline')
        rows.append(dict(tap=right['id'],paired=track['paired'],moves=[left['movement_commands'],right['movement_commands']],
            steps=track['steps'],command_ms=[left['command_to_completion_ms'],right['command_to_completion_ms']],
            release_ms=[round(k['release_to_command_ms']+k['command_to_completion_ms'],3) for k in (left,right)],
            effective_gaps=track['exposure_intervals']))
    def medians(key):return [round(statistics.median(r[key][i] for r in rows),3) for i in range(2)]
    dt=medians('command_ms')
    doc=dict(trials=[a,b],kernel=old['kernel_sha256'],runs=[old['run'],new['run']],taps=rows,
        command_medians_ms=dt,release_medians_ms=medians('release_ms'),
        observed_median_change_pct=round((dt[1]/dt[0]-1)*100,2),
        paired_moves=sum(r['paired'] for r in rows),commands=[sum(r['moves'][i] for r in rows) for i in range(2)],
        preview_fps=[k['callback_fps'] for k in (baseline,candidate)],
        max_gap_ms=[k['max_gap_ms'] for k in (baseline,candidate)],optical_focus_measured=False,
        equal_light_or_scene_verified=False)
    write_json(ROOT/f'evidence/p1/af-compare-{a}-{b}.json',doc)
    return doc
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('baseline',type=int);p.add_argument('candidate',type=int)
    a=p.parse_args();d=compare(a.baseline,a.candidate)
    print('verified',len(d['taps']),'AF windows. Median ms',d['command_medians_ms'],'overlap',d['paired_moves'])
