"""Run the CoreFoundation metadata writer used by the arm64 camera bridge."""
from pathlib import Path
import subprocess,sys,tempfile,unittest
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
from pack_ram import S

class FocusMetadata(unittest.TestCase):
    def test_current_bridge(self):
        camera=(S/'userland/src/camera_device.c').read_text()
        def section(start,end):
            a=camera.index(start)
            return camera[a:camera.index(end,a)]
        c='#include <CoreFoundation/CoreFoundation.h>\n#include <assert.h>\n#include <stdint.h>\n'
        c+=section('enum {\n\tMD_PORT','static CFStringRef md_attachment')
        c+=section('static CFNumberRef\nnumber_i','static CFNumberRef\nnumber_f')
        c+=section('static void\nmd_put','/* the frame\'s metadata, as H10ISP')
        c+=r'''
static int64_t integer(CFTypeRef obj) {
    int64_t n;
    assert(obj && CFGetTypeID(obj)==CFNumberGetTypeID());
    assert(CFNumberGetValue(obj,kCFNumberSInt64Type,&n));
    return n;
}
int main(void) {
    for(unsigned i=0;i<MD_KEYS;i++)
        md_key[i]=CFStringCreateWithCString(NULL,md_names[i],kCFStringEncodingUTF8);
    assert(CFEqual(md_key[MD_AF_STABLE],CFSTR("kFigCaptureStreamMetadata_AFStable")));
    assert(CFEqual(md_key[MD_PEAK_SUM],CFSTR("kFigCaptureStreamMetadata_FocusPeakSumArray")));
    for(int i=0;i<1000;i++) {
        struct focus_feedback fb={.valid=i%3!=0,.scanning=i%3==1,.stable=i%3==2,
                                  .locked=i%2,.peak=INT64_C(202676633600)+i};
        CFMutableDictionaryRef m=CFDictionaryCreateMutable(NULL,0,&kCFTypeDictionaryKeyCallBacks,
                                                            &kCFTypeDictionaryValueCallBacks);
        focus_metadata(m,&fb);
        assert(integer(CFDictionaryGetValue(m,md_key[MD_AF_STATUS]))==(fb.scanning ? 2 : 0));
        assert(CFDictionaryGetValue(m,md_key[MD_AF_LOCKED])==
               (fb.valid && fb.locked ? kCFBooleanTrue : kCFBooleanFalse));
        if (fb.valid) {
            CFArrayRef a=CFDictionaryGetValue(m,md_key[MD_PEAK_SUM]);
            assert(CFArrayGetCount(a)==1 && integer(CFArrayGetValueAtIndex(a,0))==fb.peak);
            assert(integer(CFDictionaryGetValue(m,md_key[MD_AF_STABLE]))==fb.stable);
        } else {
            assert(!CFDictionaryContainsKey(m,md_key[MD_AF_STABLE]));
            assert(!CFDictionaryContainsKey(m,md_key[MD_PEAK_SUM]));
        }
        CFRelease(m);
    }
    for(unsigned i=0;i<MD_KEYS;i++)CFRelease(md_key[i]);
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/'md'
            subprocess.run(['clang','-std=c11','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                '-fno-sanitize-recover=all','-framework','CoreFoundation','-x','c','-','-o',exe],
                input=c,text=True,check=True)
            subprocess.run([exe],check=True)
