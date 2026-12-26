"""Create short, silent, synthetic AVC clips with known luma and chroma.

Only the decoder fixture is embedded. No network, albums or captured media.
The independent host decode also checks B-frame order and color coordinates.
"""
from pathlib import Path
import hashlib,json,subprocess,sys
from snapshot import check

COLORS=((180,128,128),(162,44,142),(131,156,44),(112,72,58),
        (84,184,198),(65,100,212),(35,212,114),(16,128,128))
SIZES=((640,360),(854,480))
FRAMES=8
def plane(w,h,n,c):
    return b''.join(bytes([COLORS[(i+n)%8][c]])*(((i+1)*w//8)-(i*w//8)) for i in range(8))*h
def source(w,h):
    return b''.join(plane(w if not c else w//2,h if not c else h//2,n,c)
        for n in range(FRAMES) for c in range(3))
def inspect(b,w,h):
    size=w*h*3//2
    check(len(b)==size*FRAMES,'wrong decoded frame count')
    delta=[0,0,0]
    for n in range(FRAMES):
        for col in range(8):
            for c in range(3):
                pitch=w if not c else w//2
                rows=h if not c else h//2
                base=n*size+(0,w*h,w*h*5//4)[c]
                for row in range(3):
                    addr=base+((2*row+1)*rows//6)*pitch+(2*col+1)*pitch//16
                    err=abs(b[addr]-COLORS[(col+n)%8][c])
                    delta[c]=max(delta[c],err)
    check(max(delta)<=4,'anchor mismatch in reference AVC decode')
    return delta
def main(dest):
    dest=Path(dest);dest.mkdir(parents=True,exist_ok=True)
    for i,(w,h) in enumerate(SIZES):
        out=dest/f'p1-bars-{i}.mp4'
        subprocess.run(['ffmpeg','-nostdin','-v','error','-f','rawvideo','-pixel_format','yuv420p',
            '-video_size',f'{w}x{h}','-framerate','24','-colorspace','bt709',
            '-color_primaries','bt709','-color_trc','bt709','-color_range','tv','-i','pipe:0','-an','-map_metadata','-1',
            '-c:v','libx264','-profile:v','high','-threads','1','-crf','12','-g','8','-bf','2',
            '-x264-params','scenecut=0:b-adapt=0','-colorspace','bt709','-color_trc','bt709',
            '-color_primaries','bt709','-color_range','tv','-movflags','+faststart','-y',out],
             input=source(w,h),check=True)
        s=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',out]))['streams']
        check(len(s)==1 and s[0]['codec_name']=='h264' and s[0]['pix_fmt']=='yuv420p' and
              int(s[0]['nb_frames'])==FRAMES and s[0]['has_b_frames']>0 and
              (s[0]['width'],s[0]['height'])==(w,h),'unexpected clip')
        b=subprocess.check_output(['ffmpeg','-nostdin','-v','error','-i',out,'-an','-pix_fmt','yuv420p',
             '-f','rawvideo','-fps_mode','passthrough','-'])
        print(out.name,hashlib.sha256(out.read_bytes()).hexdigest(),w,h,inspect(b,w,h))
    (dest/'p1-bars.h').write_text('static const unsigned char refbars[8][3] = {\n'+
        ',\n'.join('  {%d,%d,%d}'%c for c in COLORS)+'\n};\n')
if __name__=='__main__':main(sys.argv[1])
