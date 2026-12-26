#!/usr/bin/env python3
"""Verify Apple's 20F66 distribution archive, then copy just the plain ZIP members the board needs."""
from pathlib import Path
import sys,hashlib,os,json,zipfile,plistlib,shutil,subprocess
from snapshot import check
from board import P
SRC=P/'src/raphael'
ARCHIVE=P/'downloads/iPhone10_16.5_20F66.ipsw'
SIZE=6165698198
# https://ipsw.me/download/iPhone10,6/20F66/
SHA256='c1091c401f67e3aa7cdfeb2cc19e6c79be3c957aae4e097a019e9ccea07d52f2'
IMAGES={'096-04088-077.dmg':'rootfs.dmg','096-04666-078.dmg':'cryptex-os.dmg',
        '096-03536-083.dmg':'cryptex-app.dmg','Firmware/all_flash/DeviceTree.d22ap.im4p':'DeviceTree.d22ap.im4p'}
def digest(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
def main(output):
    os.umask(0o077)
    check(output.is_dir() and not output.is_symlink() and (output/'select-system.py').is_file(),'prepare case-sensitive tree first')
    check(ARCHIVE.stat().st_size==SIZE and digest(ARCHIVE)==SHA256,'20F66 size or hash mismatch')
    print('Verified iOS 16.5 / 20F66 IPSW:',SIZE,SHA256,flush=True)
    with zipfile.ZipFile(ARCHIVE) as z:
        manifest=plistlib.loads(z.read('BuildManifest.plist'))
        check(manifest['ProductBuildVersion']=='20F66' and manifest['ProductVersion']=='16.5','build mismatch')
        check({'iPhone10,3','iPhone10,6'}<=set(manifest['SupportedProductTypes']),'device class mismatch')
        choices=[x for x in manifest['BuildIdentities'] if x.get('Info',{}).get('DeviceClass')=='d22ap']
        check(bool(choices),'missing D22AP identity')
        entries={v.get('Info',{}).get('Path'):k for x in choices for k,v in x['Manifest'].items()}
        check(set(IMAGES)<=entries.keys(),'20F66 BuildManifest paths differ')
        data={'archive_sha256':SHA256,'build':'20F66','version':'16.5','device_class':'d22ap','members':{}}
        for name,short in IMAGES.items():
            info=z.getinfo(name)
            check(z.namelist().count(name)==1 and not info.flag_bits & 1,'unexpected ZIP member')
            target=output/short
            temp=target.with_suffix(target.suffix+'.extracting')
            check(not target.is_symlink() and not temp.is_symlink(),'refusing linked input')
            h=hashlib.sha256()
            with z.open(info) as f, temp.open('wb') as out:
                while chunk:=f.read(4*1024*1024):
                    out.write(chunk); h.update(chunk)
                out.flush();os.fsync(out.fileno())
            check(temp.stat().st_size==info.file_size and digest(temp)==h.hexdigest(),'member failed readback')
            if target.exists() and digest(target)==h.hexdigest(): temp.unlink()
            else:
                temp.replace(target)
                marker={'rootfs.dmg':'rootfs','cryptex-os.dmg':'cryptex','cryptex-app.dmg':'cryptex-app'}.get(short)
                if marker: (output/('.done-'+marker)).unlink(missing_ok=True)
            data['members'][short]={'member':name,'manifest_key':entries[name],'size':info.file_size,'sha256':h.hexdigest()}
            print(short,entries[name],info.file_size,h.hexdigest(),flush=True)
    (P/'out/ipsw.json').write_text(json.dumps(data,indent=2)+'\n')
    before=SRC/'xnuloader/identity.h'
    prior=digest(before) if before.exists() else None
    subprocess.run(['bash',SRC/'xnuloader/mkidentity.sh',output/'DeviceTree.d22ap.im4p'],check=True)
    if prior: check(prior==digest(before),'identity changed from range download: rebuild loader and RAM images')
if __name__=='__main__': main(Path(sys.argv[1]))
