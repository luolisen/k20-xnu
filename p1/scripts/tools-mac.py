#!/usr/bin/env python3
"""Unpack pinned Homebrew bottles in the external work area. No brew link or global PATH edits."""
from pathlib import Path
import subprocess, os, json, hashlib, tempfile, concurrent.futures
P=Path(os.getenv('K20_WORK','/Volumes/ExStorage/k20-xnu-p1'))
dst=P/'tools/bottles'
dst.mkdir(parents=True,exist_ok=True)
lock=Path(__file__).resolve().parents[1]/'bottles.json'
if lock.exists():
    bottles=json.loads(lock.read_text())
else:
    bottles={}
    for package in ('gpatch','gnu-tar','bison'):
        m=json.loads((P/f'cache/{package}.json').read_text())
        bottles[package]=m['bottle']['stable']['files']['arm64_golden_gate']
    lock.write_text(json.dumps(bottles,indent=2)+'\n')
def install(item):
    name,rec=item
    path=P/f'cache/{name}.tar.gz'
    if not path.exists():
        url='https://ghcr.io/token?service=ghcr.io&scope=repository:homebrew/core/'+name+':pull'
        tok=json.loads(subprocess.check_output(['curl','-fsSL',url]))['token']
        subprocess.run(['curl','-fsSL','--retry','3','-K','-','-o',str(path)+'.part',rec['url']],input=f'header = "Authorization: Bearer {tok}"\n',text=True,check=True)
        Path(str(path)+'.part').replace(path)
    if hashlib.sha256(path.read_bytes()).hexdigest()!=rec['sha256']: raise ValueError(name)
    subprocess.run(['tar','-xf',str(path),'-C',str(dst)],check=True)
    print('verified',name,flush=True)
with concurrent.futures.ThreadPoolExecutor(4) as ex:
    list(ex.map(install,bottles.items()))
