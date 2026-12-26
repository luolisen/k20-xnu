"""Read only the GNSS configuration from the existing, verified offline vendor copy."""
from pathlib import Path
import argparse,json,os,runpy,re,tempfile
a=runpy.run_path(str(Path(__file__).with_name('read-board.py')))
P,sha,require,run,entries,save=[a[k] for k in ('P','sha','require','run','entries','save')]
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--xtra',action='store_true',help='read the vendor XTRA client separately')
    xtra=parser.parse_args().xtra
    require(os.getuid()!=0 and P.resolve()==P,'unprivileged guest reader required')
    os.umask(0o077)
    manifest=P/'board-inputs/manifest.json'
    require(sha(manifest)=='d3d12910d316563c19e3e62f89ff703a754230b3d7e78397e3bf756a6a382b5e','offline manifest')
    old=json.loads(manifest.read_bytes())
    vol,=[v for v in old['erofs'] if v['vendor'] and v['checked_all_files']]
    disk=P/'vendor.img'
    require(disk.resolve()==disk and sha(disk)==old['inputs']['vendor'],'wrong vendor image')
    package=P.parents[1]/'downloads'/a['DEB']
    require(package.resolve()==package and sha(package)==a['TOOL_SHA'],'reader mismatch')
    records={}
    with tempfile.TemporaryDirectory() as td,tempfile.TemporaryDirectory(dir=P,prefix='.loc-') as out:
        tmp=Path(td);root=Path(out)/'files';root.mkdir()
        run('/usr/bin/dpkg-deb','-x',package,tmp/'reader')
        def dump(*args):
            return run(tmp/'reader/usr/bin/dump.erofs','--offset='+str(vol['start']),*args,disk)
        directory='/bin/' if xtra else '/etc/'
        pattern=r'xtra-daemon' if xtra else r'(gps|izat|xtra|gnss|flp|sap|lowi|loc_launcher)\.conf'
        listing=entries(dump('--ls','--path='+directory[:-1]))
        for name,(nid,kind) in sorted(listing.items()):
            if not re.fullmatch(pattern,name):continue
            require(kind==1,'unexpected GNSS config type')
            raw=dump('--cat','--path='+directory+name)
            require(0<len(raw)<(8<<20 if xtra else 262144) and raw==dump('--cat','--nid='+str(nid)),'path/inode mismatch')
            if xtra:require(raw.startswith(b'\x7fELF'),'unexpected XTRA client')
            save(root,records,'vendor'+directory+name,raw,nid=nid,volume_start=vol['start'])
        require(('vendor/bin/xtra-daemon' if xtra else 'vendor/etc/gps.conf') in records,'missing location input')
        report=dict(tool=sha(package),source=old['inputs']['vendor'],files=records)
        dst=P/('location-client' if xtra else 'location-inputs')
        require(not dst.is_symlink(),'symlink destination')
        if dst.exists():
            require(json.loads((dst/'manifest.json').read_bytes())==report and
                all((dst/k).resolve()==dst/k and sha(dst/k)==rec['sha256'] for k,rec in records.items()),'changed GNSS config')
        else:
            (root/'manifest.json').write_text(json.dumps(report,indent=2,sort_keys=True)+'\n')
            root.rename(dst)
        print('verified offline GNSS configuration',sorted(records))
if __name__=='__main__':main()
