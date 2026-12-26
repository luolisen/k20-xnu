"""Check this phone's offline GNSS configuration without copying device context."""
import hashlib,json,subprocess,re
from snapshot import ROOT,check
from ios_images import digest
from store_recovery import write_json
from pack_ram import P
from board_inputs import BASE,verified
import loc_reference
PIN='64c30cb702dd8c1f7d4193cd2432bc4c0c9c186a'
FORMATS={4:'xtra3grcej.bin',7:'xtra3Mgrbeji.bin'}
MODEM_FORMATS={**FORMATS,8:'xtra3Mgrcej.bin'}
def origins():
    board=verified()
    base=BASE/'location-client';manifest=base/'manifest.json'
    check(manifest.resolve()==manifest and digest(manifest)=='e662fd0692b5c6c29ada293da8624af225a7b0c009ee84e1c30254806f1b8ed5','location client manifest')
    rec=json.loads(manifest.read_bytes())
    v,=[r for r in board['erofs'] if r['vendor'] and r['checked_all_files']]
    name='vendor/bin/xtra-daemon';row=rec['files'][name];f=base/name
    check(rec['source']==board['inputs']['vendor'] and rec['tool']==board['tool_sha256'] and
          f.resolve()==f and digest(f)==row['sha256'] and f.stat().st_size==row['bytes'] and
          row['volume_start']==v['start'] and row['nid']>0,'location client provenance')
    raw=f.read_bytes()
    urls=['https://path%d.xtracloud.net/%s'%(i,val) for i in (1,2,3) for val in FORMATS.values()]
    check(raw.startswith(b'\x7fELF') and all(raw.count(url.encode()+b'\0')==1 for url in urls),'different XTRA endpoints')
    return dict(sha256=row['sha256'],source=rec['source'],urls=urls,rf=loc_reference.verify_rf())
def verify():
    board=verified()
    base=BASE/'location-inputs';manifest=base/'manifest.json'
    check(manifest.resolve()==manifest and digest(manifest)=='d907a3ecea5e19d4dcfa91daf24f0886405d76723af82b48602a7b5d024f1102','location manifest')
    rec=json.loads(manifest.read_bytes())
    check(rec['source']==board['inputs']['vendor'] and rec['tool']==board['tool_sha256'],'vendor provenance')
    v,=[r for r in board['erofs'] if r['vendor']]
    for name,row in rec['files'].items():
        f=base/name
        check(base in f.parents and f.resolve()==f and f.stat().st_size==row['bytes'] and
              digest(f)==row['sha256'] and row['volume_start']==v['start'] and row['nid']>0,'location config mismatch')
    common=P/'src/board-ref/lineage-sm8150-common'
    inventory=subprocess.check_output(['git','-C',common,'show',PIN+':proprietary-files-phone.txt'],text=True)
    raw=(base/'vendor/etc/gps.conf').read_bytes()
    check('vendor/etc/gps.conf|'+hashlib.sha1(raw).hexdigest()+'\n' in inventory,'gps.conf pin')
    data={}
    for name in ('XTRA_SYSTEM_TIME_INJECT','INTERMEDIATE_POS','NMEA_PROVIDER','AGPS_CONFIG_INJECT','XTRA_THROTTLE_ENABLED'):
        value,=re.findall(r'^'+name+r'\s*=\s*(\d+)\s*$',raw.decode(),re.M)
        data[name]=int(value)
    return dict(vendor_sha256=rec['source'],gnss_config_sha256=hashlib.sha256(raw).hexdigest(),
          configurations=len(rec['files']),lineage_sm8150_common=PIN,flags=data,queries=loc_reference.verify_orbits(),
          device_written=False,location_exported=False)
if __name__=='__main__':
    result=verify()
    write_json(ROOT/'evidence/p1/gnss-vendor.json',result)
    write_json(ROOT/'evidence/p1/gnss-vendor-client.json',origins())
    print(result)
