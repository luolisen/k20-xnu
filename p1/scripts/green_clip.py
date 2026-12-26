"""Count visible green flashes in the selected off-device recording, without retaining frames."""
import argparse,json,statistics,subprocess,sys
from pathlib import Path
from snapshot import ROOT,check
from store_recovery import write_json

def spans(scores,threshold):
    groups=[]
    for i,n in enumerate(scores):
        if n<threshold:continue
        if not groups or groups[-1][-1]!=i-1:groups.append([])
        groups[-1].append(i)
    return groups
def analyze(clip):
    stream=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0',
        '-show_entries','stream=width,height,nb_frames,avg_frame_rate,duration:frame=best_effort_timestamp_time',
        '-of','json',clip]))
    meta,=stream['streams'];times=[float(x['best_effort_timestamp_time']) for x in stream['frames']]
    check((meta['width'],meta['height'],meta['avg_frame_rate'])==(540,960,'30/1') and
          len(times)==int(meta['nb_frames'])==98 and all(abs(t-i/30)<.00001 for i,t in enumerate(times)),
          'different reference capture or frame timing')
    # Count green-dominant pixels across the entire image, including the surrounding desk.
    # The downsample keeps very small colored icons out of the large-area trigger.
    w,h=135,240
    raw=subprocess.check_output(['ffmpeg','-nostdin','-v','error','-i',clip,'-map','0:v:0','-an',
        '-vf',f'scale={w}:{h}:flags=area','-pix_fmt','rgb24','-fps_mode','passthrough','-f','rawvideo','-'])
    step=w*h*3;check(len(raw)==step*len(times),'missing frame')
    scores=[]
    for i in range(0,len(raw),step):
        a=raw[i:i+step]
        score=sum(g>=64 and g>=r+45 and g>=b+45 for r,g,b in zip(a[::3],a[1::3],a[2::3]))
        scores.append(round(100*score/(w*h),3))
    threshold=8
    groups=spans(scores,threshold)
    check(len(groups)>1,'no repeated flash')
    peaks=[max(g,key=lambda x:scores[x]) for g in groups]
    gaps=[b-a for a,b in zip(peaks,peaks[1:])]
    return dict(camera='external',video_frames=len(times),fps=30,duration_s=float(meta['duration']),
                sample_grid=[w,h],green_condition='G >= 64 and G - R >= 45 and G - B >= 45',
                threshold_percent_whole_frame=threshold,percent_by_frame=scores,
                groups_at_5_8_12_percent=[len(spans(scores,k)) for k in (5,8,12)],
                episodes=[dict(first=g[0],last=g[-1],first_s=times[g[0]],peak_frame=pk,
                               peak_s=times[pk],peak_percent=scores[pk]) for g,pk in zip(groups,peaks)],
                samples_above_threshold=sum(map(len,groups)),peak_gap_frames=gaps,
                median_peak_gap_ms=round(statistics.median(gaps)*1000/30,3),
                triggered_from_user_report=True,trigger_in_clip_verified=False,
                synchronized_to_kernel_clock=False,contains_raw_media=False)
if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('clip',type=Path)
    r=analyze(a.parse_args().clip)
    print(json.dumps({k:v for k,v in r.items() if k!='percent_by_frame'},indent=2))
    write_json(ROOT/'evidence/p1/green-clip-113.json',r)
