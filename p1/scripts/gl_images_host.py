"""Compile the old and patched table logic verbatim with reference-counted test doubles."""
from pathlib import Path
import hashlib,json,re,subprocess,tempfile
from snapshot import ROOT,check
from pack_ram import P,S
from store_recovery import write_json

def subset(src):
    image=src[src.index("struct image {"):src.index("struct eagl {")]
    fields=src[src.index("\tstruct image ",src.index("struct eagl {")):src.index("\tGLuint framebuffer;")]
    methods=src[src.index('static struct image *\nimage_of(') if 'image_bucket(' not in src else
        src.index('static unsigned *\nimage_bucket('):src.index("/* Apple's OpenGL ES takes")]
    return image+"struct eagl {\n unsigned frames;\n"+fields+'};\n'+methods

def run():
    fn='userland/src/eagl.c'
    ref=subprocess.check_output(['git','-C',S,'show','56b4ec4368e3cdfc2131592796d379806f52b82d:'+fn]).decode()
    src=(S/fn).read_text()
    check('struct image images[256]' in ref and 'images_destroy(e);' in src,'unexpected EAGL source')
    report={'host_only':True,'test_doubles':['IOSurface retain/release','glDeleteTextures'],'pixel_test':False}
    for mode,txt in [('original',ref),('candidate',src)]:
        with tempfile.TemporaryDirectory(dir=P/'tmp') as wd:
            d=Path(wd)
            (d/'extracted.h').write_text(subset(txt))
            cmd=['xcrun','clang','-std=c11','-O1','-g','-fsanitize=address,undefined','-fno-sanitize-recover=all',
                 '-fno-omit-frame-pointer','-Wall','-Wextra','-Werror','-I',d]
            if mode=='original':cmd+=['-DOLD_TABLE']
            subprocess.run(cmd+[ROOT/'p1/tests/gl-images.c','-o',d/'exercise'],check=True)
            result=subprocess.check_output([d/'exercise'],text=True,timeout=90).strip()
            print(result)
            report[mode]={'sha256':hashlib.sha256(txt.encode()).hexdigest(),
                          **{k:int(v) for k,v in re.findall(r'([a-z_]+)=(\d+)',result)}}
    check(report['original']['first_reject']==257 and report['candidate']['peak']==4096 and report['candidate']['faults']==7,
          'unexpected allocation boundary')
    report['sanitizers']=['ASan','UBSan']
    return report

if __name__=='__main__':write_json(ROOT/'evidence/p1/gl-table-host.json',run())
