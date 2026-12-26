"""Build a time-bounded SM8150 orbit input from verified modem endpoints.

No device identifier, position, account, SIM or credential is sent. The
three public HTTPS resources are queried by the host, never by the phone.
"""
import argparse,email.utils,hashlib,json,mmap,os,re,struct,subprocess,tempfile,time
from pathlib import Path
from snapshot import ROOT,check
from pack_ram import P,S
from board_inputs import BASE,verified
from ios_images import digest
from store_recovery import write_json
from store_root import U
import loc_reference
FILE='xtra3Mgrcej.bin'
URLS=['https://path%d.xtracloud.net/'%i+FILE for i in (1,2,3)]
NAME='p1-orbits.bin'
MAGIC=b'P1XTRA01'
HEADER=struct.Struct('<8sQII')
TTL=6*3600
OUT=P/'out/gnss/orbits'
def source():
    m=verified()
    with (BASE/'modem.img').open('rb') as f,mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as raw:
        check(hashlib.sha256(raw).hexdigest()==m['inputs']['modem'],'wrong board modem image')
        matches=re.findall(rb'https://path[123]\.xtracloud\.net/[a-zA-Z0-9_]+\.bin\x00',raw)
        check(sorted(matches)==[u.encode()+b'\0' for u in URLS],'different modem orbit endpoints')
    return m['inputs']['modem']

def response(headers,data,now):
    # curl may report the proxy CONNECT status first. Do not follow redirects.
    block=headers.replace(b'\r\n',b'\n').strip().split(b'\n\n')[-1]
    status,*fields=block.split(b'\n')
    check(re.fullmatch(rb'HTTP/(?:1\.[01]|2|3) 200(?: OK)?',status),'unexpected HTTP status')
    def field(key):
        vals=[row.split(b':',1)[1].strip().decode('ascii') for row in fields if row.lower().startswith(key+b':')]
        check(len(vals)==1,'missing or repeated orbit header '+key.decode())
        return vals[0]
    modified=int(email.utils.parsedate_to_datetime(field(b'last-modified')).timestamp())
    check(0<=now-modified<=TTL and field(b'content-type').lower()=='application/octet-stream' and
          int(field(b'content-length'))==len(data) and 1024<=len(data)<=131072,'stale or invalid orbit file')
    return (modified,hashlib.sha256(data).hexdigest())

def fetch():
    modem=source()
    ref=loc_reference.verify_xtra()
    OUT.mkdir(parents=True,exist_ok=True,mode=0o700)
    check(OUT.resolve()==OUT,'indirect orbit directory')
    docs={}
    with tempfile.TemporaryDirectory(dir=OUT) as work:
        h=Path(work)/'headers'
        for i,url in enumerate(URLS,1):
            try:
                data=subprocess.check_output(['curl','-q','--fail','-sS','--proto','=https','--max-filesize','131072',
                    '--connect-timeout','6','--max-time','20','-D',str(h),url])
                key=response(h.read_bytes(),data,int(time.time()))
            except (subprocess.CalledProcessError,RuntimeError,ValueError,TypeError) as error:
                print('Unavailable orbit mirror',i,type(error).__name__);continue
            if key not in docs:docs[key]=(data,[])
            check(docs[key][0]==data,'inconsistent mirror bytes')
            docs[key][1].append(i)
    good=[(key,v) for key,v in docs.items() if len(v[1])>=2]
    check(len(good)==1,'no agreement between independent HTTPS endpoints')
    ((modified,sha),(body,servers)),=good
    wrapped=HEADER.pack(MAGIC,modified,len(body),8)+body
    file=OUT/(sha+'.ram')
    if not file.exists():
        with file.open('xb') as f:f.write(wrapped)
    check(file.resolve()==file and file.read_bytes()==wrapped,'changed orbit cache')
    record=dict(sha256=sha,bytes=len(body),modified=modified,downloaded=int(time.time()),mirrors=servers,
        modem_sha256=modem,endpoints=URLS,format=8,header_bytes=HEADER.size,ram_sha256=digest(file),
        reference=ref,location_sent=False,cellular_enabled=False)
    write_json(OUT/(sha+'.json'),record)
    write_json(OUT/'latest.json',record)
    write_json(ROOT/('evidence/p1/gnss-orbits-'+sha[:16]+'.json'),record)
    return record

def verify_blob(data,record,now=None):
    check(len(data)>=HEADER.size,'short orbit wrapper')
    magic,modified,n,fmt=HEADER.unpack_from(data)
    check(magic==MAGIC and fmt==8 and modified==record['modified'] and 1024<=n==len(data)-HEADER.size<=131072 and
          n==record['bytes'] and hashlib.sha256(data[HEADER.size:]).hexdigest()==record['sha256'] and
          hashlib.sha256(data).hexdigest()==record['ram_sha256'] and record['endpoints']==URLS and
          len(set(record['mirrors']))>=2 and set(record['mirrors'])<={1,2,3},'orbit payload or source changed')
    if now is not None:check(0<=now-modified<=TTL,'refresh the orbit file')

def validate(tree,stage=False):
    check(tree==U/'root-device' and (tree/'fw').resolve()==tree/'fw' and
          (tree/'fw/slpi-raphael.fw').is_file() and (tree/'bin/p1-light').is_file(),'temporary motion root required')
    dst=tree/'fw'/NAME
    if stage:
        record=json.loads((OUT/'latest.json').read_bytes())
        check(re.fullmatch('[0-9a-f]{64}',record['sha256']) and not os.path.lexists(dst),'orbit staging collision')
        data=(OUT/(record['sha256']+'.ram')).read_bytes()
        verify_blob(data,record,int(time.time()))
        with dst.open('xb') as f:f.write(data)
        dst.chmod(0o644)
    check(dst.resolve()==dst and dst.is_file() and not dst.stat().st_mode&0o022,'indirect orbit input')
    data=dst.read_bytes()
    sha=hashlib.sha256(data[HEADER.size:]).hexdigest()
    record=json.loads((ROOT/('evidence/p1/gnss-orbits-'+sha[:16]+'.json')).read_bytes())
    verify_blob(data,record,int(time.time()))
    check(record['modem_sha256']==verified()['inputs']['modem'] and record['reference']==loc_reference.verify_xtra()
          and b'P1loc: xtra_plan=' in (S/'build/artifacts/kernel.macho').read_bytes(),'wrong orbit inputs')
    return record
if __name__=='__main__':
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--stage',action='store_true')
    a=p.parse_args()
    print(validate(U/'root-device',True) if a.stage else fetch())
