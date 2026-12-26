"""Extract the production RWREC writer and exercise alignment and ring wrap with sanitizers."""
import os,subprocess,tempfile,unittest
from pathlib import Path
SRC='kernel/iokit/Kernel/MiniIOMobileFramebuffer.cpp'
S=Path(os.environ.get('K20_WORK','/Volumes/ExStorage/k20-xnu-p1'))/'src/raphael'
PRE=r'''
#include <cstdint>
#include <cstddef>
#include <cstring>
#include <cassert>
#include <vector>
#include <cstdio>
static uint64_t now_tick=1, loader_recording[3]={};
static uint64_t mach_absolute_time(){return now_tick;}
static void absolutetime_to_nanoseconds(uint64_t a,uint64_t *b){*b=a;}
static void IOLog(const char *,...){}
static const uint64_t NSEC_PER_SEC=1000000000, NSEC_PER_MSEC=1000000;
static unsigned gRecSeconds=18,gRecStart=0,gRecRing=0;
#define REC_STEP 6
struct MiniIOSurface{
    uint8_t *kpixels;
    struct {uint32_t width=1125,height=2436,bytesPerRow=4544,allocSize=4544*2436+1,offset=1,planeCount=0,bytesPerElement=4;} info;
    uint8_t *pixels(){return kpixels+info.offset;}
};
struct IOMobileFramebuffer {
    uint8_t *fRecBase=nullptr;
    uint64_t fFirstFrame=0,fRecFirst=0,fRecSize=0,fRecUsed=32;
    bool fRecDone=false,fRecWrapped=false;
    uint32_t fWidth=1125,fHeight=2436;
    void record(MiniIOSurface *);
};
'''
POST=r'''
int main(){
    static_assert(sizeof(rec_header)==32 && sizeof(rec_frame)==8,"packed capture ABI");
    constexpr uint64_t size=8+187*406*3;
    static_assert(size%8==6,"alignment regression setup");
    std::vector<uint8_t> source(4544*2436+1,0x3c),dest(32+size*3,0);
    MiniIOSurface s{};s.kpixels=source.data();
    uint8_t *corner=s.pixels()+4544+4;corner[0]=55;corner[1]=22;corner[2]=166;
    for(int trial=0;trial<7;trial++){
        IOMobileFramebuffer fb;
        fb.fRecBase=dest.data();fb.fRecSize=dest.size();gRecRing=trial!=0;
        auto *h=reinterpret_cast<rec_header *>(dest.data());*h={};h->width=187;h->height=406;
        auto input=s;
        if(trial==2)fb.fRecSize=32+size-1;
        if(trial==3)input.info.allocSize-=8*4544;
        if(trial==4)input.info.offset=input.info.allocSize+1;
        if(trial==5)input.info.bytesPerRow=100;
        if(trial==6)h->width++;
        for(int i=0;i<8;i++){fb.record(&input);now_tick+=1000000;}
        if(trial>1){assert(fb.fRecDone && h->frames==0 && fb.fRecUsed==32);continue;}
        assert(h->frames==3 && h->oldest==(trial?2u:0u) && loader_recording[1]==dest.size());
        for(int i=0;i<3;i++){
            uint8_t *slot=dest.data()+32+size*((h->oldest+i)%3);
            uint64_t when=0;memcpy(&when,slot,8);
            assert(when==(uint64_t)(i+(trial?5:0))*1000000);
            assert(slot[8]==166 && slot[9]==22 && slot[10]==55);
        }
    }
    puts("RWREC003 alignment, RGB, bounds, rollover and timestamps PASS");
}
'''
def build(src,out):
    structures=src[src.index('struct rec_header {'):src.index('extern "C" uint64_t loader_recording')]
    writer=src[src.index('void\nIOMobileFramebuffer::record('):src.index('MiniIOSurface *\nIOMobileFramebuffer::defaultSurface(')]
    out.with_suffix('.cpp').write_text(PRE+structures+writer+POST)
    subprocess.run(['c++','-std=c++17','-O1','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                    '-fno-sanitize-recover=all',out.with_suffix('.cpp'),'-o',out],check=True)
class Capture(unittest.TestCase):
    def test_production(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/'record';build((S/SRC).read_text(),exe);subprocess.run([exe],check=True)
    def test_pinned_writer_alignment_regression(self):
        src=subprocess.check_output(['git','-C',S,'show','56b4ec4368e3cdfc2131592796d379806f52b82d:'+SRC]).decode()
        # An aligned pixel source isolates the separate packed timestamp bug.
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/'record';build(src,exe)
            cpp=exe.with_suffix('.cpp');cpp.write_text(cpp.read_text().replace('offset=1,planeCount','offset=0,planeCount'))
            subprocess.run(['c++','-std=c++17','-O1','-fsanitize=undefined','-fno-sanitize-recover=all',cpp,'-o',exe],check=True)
            result=subprocess.run([exe],capture_output=True)
            self.assertNotEqual(result.returncode,0)
            self.assertIn(b'misaligned address',result.stderr)
            self.assertIn(b'rec_frame',result.stderr)
if __name__=='__main__':unittest.main()
