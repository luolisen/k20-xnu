"""Compare visible neutral text strokes on two user-approved views of the A2485.
Read native rasters only. Do not resample, export pictures or infer sensor MTF.
"""
import json,subprocess,statistics as stat
from snapshot import PRIVATE,ROOT,check
from store_recovery import write_json
from ios_images import digest

REF=PRIVATE/'observations/138/reference/phone.jpg'
RUN='20261220T102137Z'
K20=PRIVATE/'runs'/RUN/'screen-user-102535612738.png'
REGIONS=[
    ('joint_build',(303,38,1147,96),(237,1008,937,1055)),
    ('front_sensor',(303,154,1147,229),(237,1101,937,1147)),
    ('focus_request',(303,430,1147,501),(237,1315,937,1360))]
def rgb(path,w,h):
    info=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries',
        'stream=width,height,codec_name','-of','json',path]))['streams']
    check(len(info)==1 and [info[0]['width'],info[0]['height']]==[w,h] and
          info[0]['codec_name']==('mjpeg' if path==REF else 'png'),'different raster')
    frame=subprocess.check_output(['ffmpeg','-nostdin','-v','error','-i',path,'-frames:v','1',
                                    '-pix_fmt','rgb24','-f','rawvideo','-'])
    check(len(frame)==w*h*3,'short raster')
    return frame

def measure(data,w,box):
    x0,y0,x1,y1=box
    check(0<=x0<x1<=w and 0<=y0<y1<=len(data)//(3*w),'out of bounds')
    values=[]
    for y in range(y0,y1):
        for i in range((y*w+x0)*3,(y*w+x1)*3,3):
            r,g,b=data[i:i+3]
            values.append(((54*r+183*g+19*b)/256,r,g,b))
    ys=sorted(x[0] for x in values)
    lo=ys[len(ys)//10];hi=ys[len(ys)*95//100]
    check(hi-lo>40,'reference has too little visible contrast')
    def stats(rows):
        check(len(rows)>=100,'insufficient sample count')
        rgb=[round(stat.median(c),2) for c in list(zip(*rows))[1:]]
        mag=stat.median((r+b)/2-g for _,r,g,b in rows)
        return dict(n=len(rows),rgb_median=rgb,magenta_minus_green=round(mag,2),
            any_channel_clipped_pct=round(100*sum(max(q[1:])==255 for q in rows)/len(rows),2))
    span=hi-lo
    return dict(box=box,y10=round(lo,2),y95=round(hi,2),span=round(span,2),
        dark=stats([p for p in values if p[0]<=lo+.08*span]),
        edges=stats([p for p in values if lo+.3*span<=p[0]<=lo+.7*span]),
        strokes=stats([p for p in values if p[0]>=lo+.80*span]))
def report():
    check(REF.is_file() and K20.is_file() and not any(p.is_symlink() for p in (REF,K20)),'missing input')
    a,b=rgb(REF,1280,1706),rgb(K20,1080,2340)
    pairs=[dict(section=k,reference=measure(a,1280,x),raphael=measure(b,1080,y)) for k,x,y in REGIONS]
    for row in pairs:
        for which in ['reference','raphael']:
            v=row[which]
            print(row['section'],which,v['dark']['rgb_median'],v['strokes']['rgb_median'],
                  'pink', [v[k]['magenta_minus_green'] for k in ('dark','edges','strokes')], 'clip',v['strokes']['any_channel_clipped_pct'])
    d=dict(trial=138,run=RUN,reference=dict(source='other phone, user-supplied JPEG',size=[1280,1706]),
        raphael=dict(source='K20 Photos display via unscaled framebuffer PNG',size=[1080,2340]),
        user_observation=dict(display='16-inch A2485',placement='upright at keyboard edge facing screen',
                              slight_pink_cast=True,scan_code_usable=True),
        method='Three matching text passages in the two native rasters. Y=(54R+183G+19B)/256. Sample regions use 10th and 95th percentiles. Relative to that span, background <=8%, edges 30-70%, strokes >=80%. Pink metric is median((R+B)/2-G) in encoded RGB.',
        limits=['Different sensors, shutter timing, perspective, crop, JPEG and Photos rendering. Neither view is a calibrated neutral patch.',
                'No pixel alignment. No inference about absolute colour, optical focus, focus speed, working distance or screen luminance.'],
        regions=pairs)
    from pathlib import Path
    private=REF.parent/'pair.json'
    manifest=dict(ref_sha256=digest(REF),screen_sha256=digest(K20),screen=K20.name)
    if private.exists():check(json.loads(private.read_text())==manifest,'source pair changed')
    else:write_json(private,manifest)
    write_json(ROOT/'evidence/p1/camera-reference-138.json',d)
    return d
if __name__=='__main__':report()
