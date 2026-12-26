"""Replay trial 192 as a failed boot, independently of the happy path."""
import hashlib,json,os,re,subprocess
from camera_abi import T,read,symbol_table
from field_link import reads
from sensor_rpc_device import fields
from slpi_device import PRIVATE,ROOT,P,continuous,check,digest,unpack_xnup,write_json

def trace(text):
    def single(prefix,expected):
        rows=[s for s in text.splitlines() if s.startswith(prefix)]
        check(rows==[expected],'missing or inconsistent '+prefix)
    single('P1sensor: done=','P1sensor: done=10 clean=1')
    single('P1sensor: stop ','P1sensor: stop live=1 ack=1 down=1 aop_off=1 rails_off=1 thread_off=1')
    single('P1ssc: peer=','P1ssc: peer=9 port=12 lost=0 unexpected=0 opened=22 closed=22')
    single('P1launch:','P1launch: workspace=1 signature=1 requested=0')
    check(len(re.findall(r'^P1sensor: stage=10 prepared=1 started=1 state=6 linked=1 hello=1 in=\d+ out=\d+ services=9 ssc_node=9 ssc_port=12 cancel=0$',text,re.M))==1,
          'incomplete sensor interval')
    check(len(re.findall(r'^P1sdma: stage=18 on=1 index=\d+ context=\d+ sid=\d+ bytes=65536 conflict=0 changed=0 restore=1 retained=0$',text,re.M))==1,
          'ambiguous map return')
    exits=re.findall(r'com\.apple\.backboardd \[(\d+)\]\) <Notice>: exited due to SIGSEGV',text)
    faults=re.findall(r'^hakios: signal 11 at 0x1c8, pc 0x1af0a2030, lr 0x1af03a060,',text,re.M)
    check(len(exits)==len(set(exits))==len(faults)==18 and
          text.index('P1hid: make=3 ok=1')<text.index('hakios: signal 11 at 0x1c8')<text.index('P1launch:') and
          'System shell "com.apple.springboard" finished startup' not in text and
          'P1bridge:' not in text and 'panic(cpu' not in text,'unexpected crash sequence')
    measures=[fields(s,'P1bearing','cycle used available vertical matched missing tilt_avg tilt_max delta_avg delta_max')
              for s in text.splitlines() if s.startswith('P1bearing:')]
    check([v['cycle'] for v in measures]==[1,2] and all(v['matched']==v['available']==v['used']==119 and
          not v['missing'] and not v['vertical'] and all(v[k+'_avg']<=v[k+'_max']<=18000 for k in ('tilt','delta'))
          for v in measures),'invalid cross-check')
    return dict(desktop=False,failed_process='backboardd',signal='SIGSEGV',exits=len(exits),
        same_fault_sites=len(faults),first_fault_before_launch=True,compass_open_request_accepted=False,
        comparisons_centidegrees=measures,absolute_heading_verified=False,clients_closed=22,
        slpi_complete=True,slpi_cancelled=False,
        sensor_mapping_restored=True,hid_worker_completions=text.count('P1hid: done='))

def symbolicate():
    rel='System/Library/PrivateFrameworks/CoreBrightness.framework/CoreBrightness'
    image=T/'symbolicated'/rel
    blocks=subprocess.check_output(['otool','-l',image],text=True)
    m=re.search(r'sectname __text\s+segname __TEXT\s+addr (0x\w+)\s+size (0x\w+)\s+offset (\d+)',blocks)
    check(m and int(m[1],16)==0x1aef7b990 and int(m[2],16)==0x15c1c0,'unknown CoreBrightness')
    code=read('13',int(m[1],16),int(m[2],16))
    for f in (image,T/'dsc'/rel):
        with f.open('rb') as fh:
            fh.seek(int(m[3]));check(fh.read(len(code))==code,'wrong CoreBrightness export')
    symbols=symbol_table(image)
    check(symbols['__ZN4AABC27getALSSensorTypeFromServiceEP20__IOHIDServiceClient']+32==0x1af0a2030 and
          symbols['-[CBABModuleiOS shouldMitigateHarmony:]']+56==0x1af03a060 and
          symbols['-[CBDisplayContaineriOS setColorMitigations]']+336==0x1af06e7b4,'wrong 20F66 stack')
    return dict(framework='CoreBrightness',text_sha256=hashlib.sha256(code).hexdigest(),exports_checked=2,
        call_chain=['CBDisplayContaineriOS.setColorMitigations','CBABModuleiOS.shouldMitigateHarmony',
                    'AABC.getALSSensorTypeFromService'])

def report():
    ev=ROOT/'evidence/p1'
    e=json.loads((ev/'ios-192.json').read_bytes())
    ret=e['returned_store'];run=e['run'];d=PRIVATE/'runs'/run
    check(run=='20261220T192455Z' and e['installed_source']['data']=='ram' and e['manual_return_verified'] and
          not e['springboard_finished'] and e['complete_final_log'] and not e['kernel_panic_in_received_log'] and
          ret==json.loads((d/'returned-store.json').read_bytes()) and ret['desktop'] and ret['installed_slot_verified']
          and ret['counter']==163 and ret['run']=='20261220T192853Z','boot evidence mismatch')
    final=json.loads((ev/('store-live-'+ret['run']+'.json')).read_bytes())
    io=final['io']
    check(final['boot']==ret['run'] and final['clean'] and final['orderly'] and final['package']==ret['package']
          and final['data'][1]==ret['counter'] and io['checked']==io['bytes']>0 and not io['errors'],'unverified return')
    v=P/'out/validated/ios-192'
    xn=unpack_xnup((d/'ios.xnup').read_bytes())
    for k,f,sha in [('kernel','kernel.macho','kernel_sha256'),('ramdisk','root-device.apfs','root_sha256')]:
        check(xn[k]==(v/f).read_bytes() and digest(v/f)==e[sha],'different trial input')
    fs=reads(d,d);raw,excluded=continuous(fs)
    check(not excluded,'unexpected omissions')
    text=raw[:raw.rfind(b'\n')+1].decode('utf8','replace').replace('\r','')
    result=dict(trial=192,run=run,accepted=False,kernel_sha256=e['kernel_sha256'],root_sha256=e['root_sha256'],
        coverage=dict(files=len(fs),bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest()),
        returned_store=ret,return_io=io,core_brightness=symbolicate(),**trace(text))
    write_json(ev/'compass-failure-192.json',result)
    return result

if __name__=='__main__':
    os.umask(0o077)
    print(json.dumps(report(),indent=2))
