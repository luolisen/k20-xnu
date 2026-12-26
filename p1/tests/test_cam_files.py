from pathlib import Path
import shutil,struct,subprocess,tempfile,unittest
P1=Path(__file__).resolve().parents[1]
class Files(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.exe=Path(cls.tmp.name)/'files'
        subprocess.run(['clang','-std=gnu11','-O1','-Wall','-Wextra','-Werror',
              '-fsanitize=address,undefined','-fno-sanitize-recover=all',
              P1/'tests/cam_files.c','-o',cls.exe],check=True)
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/'DCIM';self.dir=self.root/'100APPLE';self.dir.mkdir(parents=True)
    def report(self,*opts):
        out=subprocess.check_output([self.exe,self.root,*opts],text=True,timeout=8)
        return list(map(int,out.split()))
    def test_no_follow(self):
        (self.dir/'a.JpG').write_bytes(b'a'*4)
        (self.dir/'b.HEIC').touch()
        (self.dir/'c.mov').symlink_to(self.dir/'a.JpG')
        (self.root/'101APPLE').symlink_to(self.dir)
        (self.root/'ABCAPPLE').mkdir()
        (self.root/'ABCAPPLE/d.mov').touch()
        self.assertEqual(self.report(),[1,2,4,0,0,0,0,0,0,1,2,0])
        self.assertEqual(self.report('formats'),[1,1,0,0,0,0])
    @unittest.skipUnless(shutil.which('ffmpeg'),'needs ffmpeg')
    def test_video_codec_and_transform(self):
        for codec,tag in (('libx264','avc1'),('libx265','hvc1')):
            dst=self.dir/'test.MOV'
            cmd=['ffmpeg','-v','error','-f','lavfi','-i','color=c=gray:s=64x64:r=10:d=1',
                 '-c:v',codec,'-tag:v',tag,'-preset','ultrafast','-threads','1']
            if codec=='libx265':cmd+=['-x265-params','log-level=error:pools=none']
            subprocess.run(cmd+[dst],check=True,timeout=20)
            data=bytearray(dst.read_bytes())
            base=data.index(b'tkhd')+4
            start=base+(52 if data[base] else 40)
            unit=1<<16
            for matrix,active,reflection in [((unit,0,0,unit),1,0),((0,unit,-unit,0),1,0),
                   ((-unit,0,0,unit),1,1),((0,unit,unit,0),1,1),((unit,0,0,0),0,0)]:
                a,b,c,d=matrix
                struct.pack_into('>5i',data,start,a,b,0,c,d)
                dst.write_bytes(data)
                self.assertEqual(self.report('formats'),[0,0,int(tag=='avc1'),int(tag=='hvc1'),active,reflection])
            dst.unlink()
    def test_bad_boxes(self):
        cases=[b'',b'x',struct.pack('>I4sQ',1,b'moov',2**64-1),struct.pack('>I4s',3,b'trak'),
            struct.pack('>I4s',8,b'free')*2050,struct.pack('>I4s4s',12,b'moov',b'fail')]
        for i,b in enumerate(cases):(self.dir/(str(i)+'.mov')).write_bytes(b)
        self.assertEqual(self.report(),[1,0,0,len(cases),sum(map(len,cases)),0,0,0,0,1,0,0])
    def test_unfinished_mov(self):
        dst=self.dir/'partial.MOV'
        ftyp=struct.pack('>I4s8s',16,b'ftyp',b'qt  '+bytes(4))
        mdat=struct.pack('>I4sI',0,b'mdat',1)
        dst.write_bytes(ftyp+mdat)
        self.assertEqual(self.report('boxes'),[1,1,0,1,0])
        self.assertEqual(self.report()[5:9],[0]*4)
        dst.write_bytes(ftyp+struct.pack('>I4s',16,b'moov')+b'bad')
        self.assertEqual(self.report('boxes'),[0,1,0,0,0])
    @unittest.skipUnless(shutil.which('ffmpeg'),'needs ffmpeg')
    def test_sound_without_video(self):
        dst=self.dir/'sound.MOV'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=frequency=550:duration=1',
                        '-c:a','aac',dst],check=True,timeout=20)
        self.assertEqual(self.report()[5:9],[0,0,0,0])
        tracks=self.report('tracks')
        self.assertEqual(tracks[:3],[0,0,1])
        self.assertGreater(tracks[3],0)
        self.assertGreater(tracks[5],0)
        self.assertEqual(tracks[4],tracks[5])
        dst.write_bytes(dst.read_bytes()[:-1])
        self.assertEqual(self.report('tracks'),[0]*6)
    @unittest.skipUnless(shutil.which('ffmpeg'),'needs ffmpeg')
    def test_real_mov(self):
        for audio in (False,True):
            dst=self.dir/('av.MOV' if audio else 'v.mov')
            cmd=['ffmpeg','-v','error','-f','lavfi','-i','color=c=gray:s=64x64:r=20:d=1']
            if audio:cmd+=['-f','lavfi','-i','sine=frequency=550:duration=1','-c:a','aac']
            subprocess.run(cmd+['-c:v','mpeg4','-t','1',dst],check=True,timeout=20)
            n=1+int(audio)
            self.assertEqual(self.report()[5:],[n,int(audio),20*n,1000*n,0,0,0])
            self.assertEqual(self.report('boxes'),[n,n,n,n,0])
            (self.dir/('truncated%d.mp4'%n)).write_bytes(dst.read_bytes()[:-5])
            self.assertEqual(self.report()[5:],[n,int(audio),20*n,1000*n,0,0,0])
            self.assertEqual(self.report('boxes'),[n,n+1,n,n+1,0])
            (self.dir/('truncated%d.mp4'%n)).unlink()
