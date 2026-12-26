#!/usr/bin/env python3
"""Validate local NV recovery inputs without opening any device or publishing NV hashes."""
from pathlib import Path
from snapshot import PRIVATE,ROOT,check
import csv,hashlib,json,os,stat,subprocess,sys
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def main(d):
    os.umask(0o077)
    check('FileVault is On' in subprocess.check_output(['fdesetup','status'],text=True),'encrypted storage required')
    base=PRIVATE/'pre-p1'
    check(d.is_dir() and d.resolve()==d and base.resolve()==base,'check input path')
    old=json.loads((base/'snapshot.json').read_text())['files']
    with (ROOT/'evidence/android-gpt.tsv').open() as f:
        sizes={r['partition_name']:int(r['size_bytes']) for r in csv.DictReader(f,delimiter='\t')}
    vault=PRIVATE/'user-radio'/d.name
    vault.mkdir(mode=0o700,parents=True,exist_ok=True)
    check(vault.resolve()==vault and not vault.stat().st_mode&0o077,'unsafe vault path')
    report={};private={}
    for part in ('fsc','fsg','modemst1','modemst2'):
        name=part+'.img';p=d/name
        check(stat.S_ISREG(p.lstat().st_mode) and p.stat().st_size==sizes[part],part+' geometry')
        check(digest(base/name)==old[name]['sha256'],part+' pre-P1 copy changed')
        data=p.read_bytes()
        check(len(data)==sizes[part],part+' incomplete')
        h=hashlib.sha256(data).hexdigest()
        check(h==digest(p),part+' input changed')
        saved=vault/name
        if not saved.exists():
            with saved.open('xb') as f: f.write(data); f.flush(); os.fsync(f.fileno())
        check(not saved.is_symlink() and digest(saved)==h,part+' archived copy differs')
        private[name]=h
        report[part]={'bytes':len(data),'matches_gpt_size':True,'uniform_content':data.count(data[:1])==len(data),'archive_readback':True,'identical_to_pre_p1':h==old[name]['sha256']}
        print(part,report[part])
    (vault/'sha256.json').write_text(json.dumps(private,indent=2)+'\n')
    (ROOT/'evidence/p1/user-radio-check.json').write_text(json.dumps(report,indent=2)+'\n')
if __name__=='__main__': main(Path(sys.argv[1]).absolute())
