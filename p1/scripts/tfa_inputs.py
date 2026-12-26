"""Decode only the exact bound handset's volatile TFA9874 settings.
No I/O on the amplifier. Exclude firmware patches and the profile default tail.
"""
import argparse,hashlib,json,re,struct,zlib
from snapshot import PRIVATE,ROOT,adb,adbtext,check,identity,save
from pack_ram import S
import board_refs as refs,ram,store_recovery as media
from ios_images import digest
FOLDER=PRIVATE/'audio'
IMAGE=FOLDER/'tfa98xx.cnt'
REMOTE='/vendor/firmware/'+IMAGE.name
REF='audio-kernel/asoc/codecs/tfa98xx/'
def fetch():
    lock=media.scoped()
    check(identity()==(ram.PRE/'.target').read_text() and adbtext('readlink -f '+REMOTE)==REMOTE,'handset or source mismatch')
    FOLDER.mkdir(mode=0o700,exist_ok=True)
    check(FOLDER.resolve()==FOLDER and not FOLDER.stat().st_mode&0o077,'private folder required')
    info=save(FOLDER,IMAGE.name,adb('cat '+REMOTE),int(adbtext('stat -c %s '+REMOTE)),adbtext('sha256sum '+REMOTE).split()[0])
    media.write_json(FOLDER/'tfa-source.json',dict(info,source=REMOTE))

def decode(b):
    check(b[:6]==b'PM3_01' and len(b)==510 and struct.unpack_from('<II',b,6)==(len(b),zlib.crc32(b[14:])),'bad container/CRC')
    check(b[32:40]==b'TFA9874\0' and struct.unpack_from('<HHH',b,40)==(1,1,0),'bad component count')
    def ptr(i):
        a=struct.unpack_from('<I',b,i)[0]
        return a>>24,a&0xffffff
    def settings(kind,i):
        if kind==2:
            reg,v,mask=struct.unpack_from('<BHH',b,i)
            check(mask==65535 and reg in [15,160,161],'unknown register patch')
            return reg,mask,v
        check(kind==16,'unsupported profile record')
        v,f=struct.unpack_from('<HH',b,i)
        w=(f&15)+1;pos=(f>>4)&15
        check(w+pos<=16 and v<1<<w,'invalid bit field')
        return f>>8,((1<<w)-1)<<pos,v<<pos
    t,d=ptr(46);check(t==0 and b[d:d+4]==bytes([37,0,52,0]),'device identity')
    dev=[ptr(d+12+4*n) for n in range(b[d])]
    check([t for t,i in dev]==[2]*3+[16]*32+[5,1],'unexpected section order')
    p=dev[-1][1];check(struct.unpack_from('<BBH',b,p)==(9,0,0x1234),'profile layout')
    st,name=ptr(p+4)
    check(st==3 and b[name:name+8]==b'speaker\0','wrong profile')
    items=[ptr(p+8+4*n) for n in range(b[p]-1)]
    check([t for t,i in items]==[16]*4+[17]+[16]*3,'unexpected restore tail')
    return [settings(t,i) for t,i in dev[:-2]+items[:4]]

def verify():
    c=json.loads((FOLDER/'tfa-source.json').read_text())
    check(c['source']==REMOTE and c['bytes']==IMAGE.stat().st_size and c['sha256']==digest(IMAGE),'changed input')
    h=(S/'kernel/bsd/dev/hakios.raphael-tfa-settings.h').read_text()
    check('tfa98xx.cnt SHA256 '+c['sha256'] in h,'wrong vendor container')
    def kernel(name):
        group=h.split('rtfa_'+name+'[] = {')[1].split('};')[0]
        return [tuple(int(n,16) for n in x) for x in re.findall(r'\{(0x\w+),(0x\w+),(0x\w+)\},',group)]
    board=decode(IMAGE.read_bytes())
    check(board==kernel('board') and len(board)==39,'device profile differs from driver')
    init=refs.source(REF+'src/tfa_init.c').read_text()
    body=init.split('case 0x0c74:')[1].split('break;')[0]
    factory=[(int(a,16),65535,int(v,16)) for a,v in re.findall(r'reg_write\(tfa, (0x\w+), (0x\w+)\);',body)]
    check(len(factory)==13 and factory==kernel('optimal'),'unsupported optimal settings')
    names=refs.source(REF+'inc/tfa9874_tfafieldnames.h').read_text()
    fields={'PWDN':0,'AMPE':0x30,'OPENMTP':0x1e0,'DCOCPOK':0x1010,'OTDS':0x1020,'OCDS':0x1030,
            'UVDS':0x1040,'TDMERR':0x1060,'NOCLK':0x1070,'CLKS':0x1170,'SWS':0x11d0,'AMPS':0x11e0,'MANSCONF':0x0120,'TDMSLLN':0x2144,'TDMSSIZE':0x2224}
    for k,v in fields.items():
        check(re.search(r'TFA9874_BF_'+k+r'\s*=\s*0x%04x,' %v,names),'changed field '+k)
    pin=refs.source('drivers/pinctrl/qcom/pinctrl-sm8150.c').read_text()
    check(all('PINGROUP(%d, SOUTH, '%n in pin for n in [59,114,115,137,138,139]),'TLMM mismatch')
    result=dict(container_match=True,crc32_pass=True,xiaomi_source=refs.REV,profile='speaker',
        pinctrl_match=True,revision_for_factory_settings='0c74',board_records=len(board),factory_records=len(factory),
        verified_fields=len(fields),default_tail_applied=False,amplifier_tested=False)
    media.write_json(ROOT/'evidence/p1/tfa-inputs.json',result)
    return result
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--fetch',action='store_true')
    if ap.parse_args().fetch:fetch()
    print(verify())
