"""Extract the actual GLES dispatch ABI from the checked generation inputs."""
import re,sys
from pathlib import Path
from snapshot import ROOT,check
from pack_ram import S

def generate(gen,src_name='gl-surfaces'):
    slots={}
    for s in (S/'userland/src/eagl_slots.txt').read_text().splitlines():
        row=s.partition('#')[0].split()
        if not row:continue
        for name in row[2:]:
            if name.startswith('gl'):slots.setdefault(name,[]).append(int(row[0],16))
    check(src_name in ('gl-surfaces','gl-reuse'),'unexpected GL workload')
    src=(ROOT/'p1/src'/(src_name+'.c')).read_text()
    names=set(re.findall(r'call_(gl\w+)\(',src))
    check(names and len(names)>=20,'no exercise functions')
    text=gen.read_text()
    print('#include <OpenGLES/ES3/gl.h>')
    for name in sorted(names):
        offsets=slots[name]
        decl=re.findall(r'^extern ([^;]+?)\b'+name+r'\(([^;]*)\);$',text,re.M)
        check(len(set(offsets))==len(decl)==1,'ambiguous GLES binding '+name)
        off=offsets[0]
        check(off%8==0 and 0<off<0x440*8,'slot bounds')
        ret,args=decl[0]
        types='' if args=='void' else ', '+args
        print(f'#define call_{name}(v,...) (({ret}(*)(void *{types})) (v)[{off//8}])((v)[0], ##__VA_ARGS__)')
if __name__=='__main__':generate(Path(sys.argv[1]),*sys.argv[2:])
