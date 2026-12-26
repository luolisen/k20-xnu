#!/usr/bin/env python3
"""Save only the delta against the replayed P1 tree. No staging or reset in the working tree."""
import argparse,difflib,runpy,subprocess,tempfile,re
from pathlib import Path
core=runpy.run_path(str(Path(__file__).with_name('check-series.py')))
S,patches,base,check=(core[n] for n in ('S','PATCHES','BASE','check'))
ap=argparse.ArgumentParser()
ap.add_argument('label')
ap.add_argument('paths',nargs='+')
a=ap.parse_args()
check(re.fullmatch(r'[0-9]{3}-[a-z0-9-]+',a.label),'invalid patch name')
n=int(a.label[:3])
with tempfile.TemporaryDirectory() as tmp:
    old=Path(tmp)
    series,touched=core['replay'](old,n-1)
    check(len(series)==n-1,'previous series incomplete')
    out=patches/(a.label+'.patch')
    check(not [p for p in patches.glob(f'{n:03d}-*.patch') if p!=out],'ambiguous patch number')
    files=[]
    for name in sorted(set(a.paths)):
        check(re.fullmatch(r'[A-Za-z0-9_.+-]+(/[A-Za-z0-9_.+-]+)+',name) and '..' not in Path(name).parts,'unexpected name')
        prev=(old/name).read_bytes().decode() if name in touched else subprocess.check_output(['git','-C',S,'show',base+':'+name]).decode()
        now=(S/name).read_bytes().decode()
        check(prev!=now and prev.endswith('\n') and now.endswith('\n'),'unchanged or missing newline '+name)
        files.extend(difflib.unified_diff(prev.splitlines(True),now.splitlines(True),'a/'+name,'b/'+name))
    out.write_text(''.join(files))
    print(out.name,len(files),'lines')
