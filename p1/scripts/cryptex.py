#!/usr/bin/env python3
"""Preserve Apple archive metadata that 7-Zip on a macOS build volume cannot carry."""
from pathlib import Path,PurePosixPath
import sys,os,stat,runpy,subprocess
from snapshot import check
BASE=Path('/Volumes/K20P1Build/build/sysimage')
def main():
    selector=runpy.run_path(str(BASE/'select-system.py'))
    original=(BASE/'system.manifest').read_text()
    more=['100755\t0\t0\tsbin/launchd.ios\t\n']
    for which,name,vol in [('os','cryptex','OS'),('app','cryptex-app','App')]:
        listing=BASE/f'cryptex-{which}.slt'
        with listing.open('wb') as f:
            subprocess.run(['7z','l','-slt',listing.with_suffix('.dmg')],stdout=f,check=True)
        root=BASE/name
        check(root.is_dir() and not root.is_symlink(),'bad cryptex root')
        meta={}; n=0;cache_count=0;links=0
        more.append(f'40755\t0\t0\tSystem/Cryptexes/{vol}\t\n')
        for e in selector['entries'](listing):
            rel=e['Path']; parts=PurePosixPath(rel).parts
            mode=selector['mode_bits'](e['Mode'])
            if not mode or e.get('Alternate Stream')=='+':continue
            check(parts and '..' not in parts and not PurePosixPath(rel).is_absolute() and '\t' not in rel,'unexpected path')
            if vol=='OS' and (rel=='System/DriverKit' or rel.startswith('System/DriverKit/')):continue
            p=root/rel
            if vol=='OS' and rel.startswith('System/Library/Caches/com.apple.dyld/'):
                if '.symbols' in rel:continue
                check(len(parts)==5 and parts[-1].startswith('dyld_shared_cache_arm64'),'unexpected dyld member')
                p=BASE/'20F66__iPhone10,3_6'/parts[-1]
                cache_count+=1
            link=e.get('Symbolic Link','')
            if stat.S_ISREG(mode):
                check(p.is_file() and not p.is_symlink() and p.stat().st_size==int(e['Size'] or 0),f'{rel}: missing or incomplete (expected {e["Size"]} bytes)')
                n+=1
            elif stat.S_ISLNK(mode):
                check(link and '\t' not in link,'bad symbolic link')
                if p.is_symlink():check(os.readlink(p)==link,'changed symlink '+rel)
                elif p.exists():
                    # Some 7-Zip versions create one zero-length regular file in place of a two-hop link.
                    check(rel=='usr/lib/libstdc++.dylib' and link=='libstdc++.6.dylib' and p.is_file() and not p.stat().st_size and p.parent.resolve()==p.parent,'unexpected link extraction')
                    p.unlink()
                links+=1
            check(rel not in meta,'duplicate '+rel)
            meta[rel]=f'{mode:o}\t{e.get("User ID") or 0}\t{e.get("Group ID") or 0}\tSystem/Cryptexes/{vol}/{rel}\t{link}\n'
        check(n>0 and (vol!='OS' or cache_count==43),'missing cryptex files')
        more.extend(meta[k] for k in sorted(meta))
        print(vol,n,'verified files,',links,'links,',cache_count,'dyld files')
    (BASE/'p1.manifest').write_text(original+''.join(more))
if __name__=='__main__':main()
