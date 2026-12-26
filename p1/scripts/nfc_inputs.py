"""Verify the Raphael NQ bus, pads and normal-mode controls. No device access."""
from pathlib import Path
import json,re,os
from snapshot import ROOT,check
from pack_ram import S
from store_recovery import write_json
import board_inputs as board,board_refs as refs
from board import cells

BUS='/soc/i2c@a84000'
NODE=BUS+'/nq@28'
TL='/soc/pinctrl@03000000'
PADS=[39,40,47,48,103]
def layout(dt):
    n=board.nfc(dt);b=dt[BUS];node=dt[NODE]
    check(n['pins']==dict(irq=47,ven=103,firm=48,clkreq=113) and n['address']==40 and
          n['config_firmware']=='libsn100u_fw.so' and b['status']==b'ok\0' and
          b['compatible']==b'qcom,i2c-geni\0' and cells(b['reg'])==[0xa84000,0x4000] and
          cells(node['interrupts'])==[47,0] and node['interrupt-parent']==dt[TL]['phandle'] and
          node.get('status',b'ok\0') in (b'ok\0',b'okay\0') and
          [k for k in dt if k.startswith(BUS+'/')]==[NODE],'different NQ platform')
    def ph(root,key):
        a=cells(dt[root][key])
        m={v['phandle']:k for k,v in dt.items() if 'phandle' in v}
        return [m[i.to_bytes(4,'big')] for i in a]
    for active in (0,1):
        state='pinctrl-'+str(active)
        groups=ph(BUS,state)+ph(NODE,state)
        expected=[([39,40],'gpio' if active else 'qup9','bias-pull-up' if active else 'bias-disable'),
                  ([47],'gpio','bias-pull-up'),([48,103],'gpio','bias-disable' if active else 'bias-pull-up'),
                  ([113],'gpio','bias-disable' if active else 'bias-pull-up')]
        check(len(groups)==4,'missing pin configuration')
        for path,(gp,func,bias) in zip(groups,expected,strict=True):
            cfg=dt[path+'/config'];mux=dt[path+'/mux']
            p=b''.join(b'gpio%d\0'%x for x in gp)
            check(cfg['pins']==mux['pins']==p and cells(cfg['drive-strength'])==[2] and
                  cfg[bias]==b'' and mux['function']==func.encode()+b'\0','different NFC pin mux')
    # Check all references to the five pin groups, including alternate SPI
    # and PCIe consumers. An enabled alternate owner blocks the experiment.
    active=set();off=set();indices=set()
    for path,val in dt.items():
        if not path.endswith('/mux') or not {b'gpio%d'%k for k in PADS}.intersection(val.get('pins',b'').split(b'\0')):continue
        if 'phandle' in dt[path[:-4]]:indices.add(cells(dt[path[:-4]]['phandle'])[0])
    for path,val in dt.items():
        for key,raw in val.items():
            if not re.fullmatch('pinctrl-[0-9]+',key) or not indices.intersection(cells(raw)):continue
            (off if val.get('status')==b'disabled\0' else active).add(path)
    check(active=={BUS,NODE} and off=={'/soc/qcom,pcie@40004000','/soc/spi@a84000','/soc/i2c@0xc90000',
          '/soc/spi@c90000'},'ambiguous NFC GPIO owner')
    check(cells(dt['/soc/qcom,pcie@40004000']['clkreq-gpio'])==cells(dt[TL]['phandle'])+[103,0],
          'unexpected PCIe GPIO binding')
    base,span,*_=cells(dt[TL]['reg'])
    vendor=refs.source('drivers/pinctrl/qcom/pinctrl-sm8150.c').read_text()
    for fragment in ('.ctl_reg = base + REG_SIZE * id,','.io_reg = base + 0x4 + REG_SIZE * id,',
                     '.intr_cfg_reg = base + 0x8 + REG_SIZE * id,','.intr_enable_bit = 0,',
                     '.oe_bit = 9,','.in_bit = 0,','.out_bit = 1,'):
        check(fragment in ' '.join(vendor.split()),'different TLMM layout')
    values=dict(re.findall(r'^#define\s+(NORTH|EAST|WEST|REG_SIZE)\s+(0x[\da-fA-F]+)',vendor,re.M))
    check(base==0x3000000 and int(values['REG_SIZE'],16)==4096,'different TLMM map')
    pads=[]
    for pin in PADS+[113]:
        part,=re.findall(r'\['+str(pin)+r'\]\s*=\s*PINGROUP\('+str(pin)+r',\s*(\w+),',vendor)
        address=base+int(values[part],16)+4096*pin
        check(base<=address<base+span-11 and (part=='WEST')==(pin==113),'unknown pad tile')
        if pin!=113:pads.append(dict(pin=pin,tile=part,base=address-4096*pin))
    return dict(address=n['address'],pins=n['pins'],pads=pads,disabled=sorted(off),clkreq_access=False,
                firmware_reference=n['config_firmware'],nci_version_observed=False)
def verify():
    board.verified()
    doc=layout(board.tree())
    source=refs.source('drivers/nfc/nq-nci.c').read_text()
    check('gpio_direction_output(platform_data->en_gpio, 0)' in source and
          'gpio_direction_output(platform_data->firm_gpio, 0)' in source and
          'gpio_direction_input(platform_data->irq_gpio)' in source and
          'i2c_master_recv(nqx_dev->client, tmp, count)' in source and
          re.search(r'#if 0\s*/\* Check for availability[^*]+\*/\s*static int nfcc_hw_check',source),
          'unverified NQ source')
    path=ROOT/'p1/src/p1-nfc.inc'
    pairs=[(int(a),int(v,16)) for a,v in re.findall(r'\{(\d+),(0x[0-9a-fA-F]+)\}',path.read_text().split('_Static_assert')[0])]
    check(pairs==[(v['pin'],v['base']) for v in doc['pads']] and path.read_bytes()==
          (S/'kernel/bsd/dev'/path.name).read_bytes(),'incorrect board addresses')
    doc.update(micode=refs.REV,offline=True,source_manifest=board.MANIFEST)
    return doc
def core():
    baseline=json.loads((ROOT/'evidence/p1/nfc-device-177.json').read_bytes())
    check(baseline['mode']==1 and baseline['writes']==0 and baseline['samples']==8 and baseline['stable'] and
          [(q['pin'],q['cfg'],q['io'],q['irq']) for q in baseline['pins']]==
          [(39,1,1,226),(40,1,1,226),(47,1,0,226),(48,1,0,226),(103,512,3,226)],'NFC baseline changed')
    path=ROOT/'p1/src/p1-nci.inc'
    check(path.read_bytes()==(S/'kernel/bsd/dev'/path.name).read_bytes(),'untracked NCI implementation')
    vendor=refs.source('drivers/nfc/nq-nci.c').read_text()
    for name,cmd in [('reset',[32,0,1,0]),('init',[32,1,0])]:
        rows=re.findall(r'nci_'+name+r'_cmd\[(\d+)\] = (0x[0-9a-fA-F]+);',vendor)
        check([(int(i),int(c,16)) for i,c in rows]==list(enumerate(cmd)),'incorrect NCI control frame')
    check(re.search(r'#define MAX_RETRY_COUNT\s+3\b',vendor) and 'nqx_standby_write(' in vendor and
          'usleep_range(1000, 1100);' in vendor,'unknown standby timing')

def normal():
    dt=board.tree();node=dt[NODE]
    check('qcom,nq-esepwr' not in node and 'qcom,clk-src' not in node and
          cells(node['qcom,nq-firm'])[1:]==[48,0] and cells(node['qcom,nq-ven'])[1:]==[103,0],
          'different NQ power controls')
    vendor=refs.source('drivers/nfc/nq-nci.c').read_text()
    power=vendor.split('int nfc_ioctl_power_states(',1)[1].split('} else if (arg == 2)',1)[0]
    off,on=power.split('} else if (arg == 1)')
    for state,enable in ((off,0),(on,1)):
        a=state.index('gpio_set_value(nqx_dev->firm_gpio, 0);')
        b=state.index('usleep_range(10000, 10100);',a)
        c=state.index('gpio_set_value(nqx_dev->en_gpio, %d);'%enable,b)
        check(a<b<c<state.index('usleep_range(10000, 10100);',c) and
              'gpio_set_value(nqx_dev->firm_gpio, 1)' not in state,'unexpected NQ normal power state')
    path=ROOT/'p1/src/p1-nq-power.inc'
    check(path.read_bytes()==(S/'kernel/bsd/dev'/path.name).read_bytes(),'untracked NQ normal power')

def polling():
    b=json.loads((ROOT/'evidence/p1/nfc-device-179.json').read_bytes())
    check(b['normal_power_cycle'] and b['core_verified'] and b['capabilities']['version']==32 and
          b['capabilities']['manufacturer_id']==4 and {1,2}<=set(b['capabilities']['interfaces']) and
          b['capabilities']['config_kept'],'missing NCI 2.0 capabilities')
    text=(board.INPUT/'vendor/etc/libnfc-nci.conf').read_text(encoding='latin1')
    check(re.findall(r'^POLLING_TECH_MASK=(\S+)',text,re.M)==['0x4F'] and
          re.findall(r'^NFA_DM_DISC_DURATION_POLL=(\d+)',text,re.M)==['500'],'different poll defaults')
    path=ROOT/'p1/src/p1-nq-poll.inc'
    check(path.read_bytes()==(S/'kernel/bsd/dev'/path.name).read_bytes(),'untracked NQ polling')

def profile(args,mode):
    check(mode in (1,2,3,4) and all(args.count(k)==1 for k in
          ('ufs=2','ufs_write=0','modem=0','p1_rmtfs=1','adsp=0','ipa_preboot=2','cpufreq=3','power_policy=1',
           'cpus=7','p1_nfc='+str(mode))) and len(args)==len({s.partition('=')[0] for s in args}) and
          not any(k.startswith(('cam','btr=','mic=','sound','p1_slim=','p1_av=','p1_bus=','var_hfs=','p1_join=',
             'loader_return_after=','rec_','p1_cut=','p1_rf=','p1_hobs=')) for k in args),'incorrect RAM NFC profile')
def client(tree):
    from pack_ram import P
    from ios_images import digest
    import plistlib
    src=ROOT/'p1/src'
    probe=tree/'bin/p1-nci'
    jobs=(tree/'etc/rc.jobs').read_bytes()
    check((src/'p1-nci-state.h').read_bytes()==(S/'kernel/bsd/dev/p1-nci-state.h').read_bytes()
          and probe.resolve()==probe and probe.is_file() and digest(probe)==digest(P/'out/probes/p1-nci')
          and jobs==(src/'rc-device').read_bytes()+b'/redwood/bin/p1-nci &\n','unverified NCI reader')
    code=probe.read_bytes()
    check(all(k in code for k in (b'kern.p1_nci_state',b'P1nuser:',b'P1cnfc:',b'CoreNFC.framework/',
          b'NFCReaderSession',b'NFCNDEFReaderSession',b'readingAvailable')) and
          not any(k in code for k in (b'beginSession',b'connectToTag:',b'writeNDEF:',b'invalidateSession',
              b'sendCommandAPDU:',b'initWithDelegate:')),'unexpected Core NFC workload')
    for path in (tree/'LaunchDaemons').glob('*.plist'):
        job=plistlib.loads(path.read_bytes())
        check(not any('nfcd' in str(k).lower() for k in
            (job.get('Label'),job.get('Program'),job.get('ProgramArguments'))),'concurrent NFC daemon')

def image(small,mode=None):
    from store_root import U,matches_image
    tree=U/'root-device'
    if os.path.lexists(tree/'bin/p1-nci'):
        check(mode==4 and b'p1_nci_state' in (S/'build/artifacts/kernel.macho').read_bytes(),
              'incompatible NFC profile')
        client(tree)
    else:
        check((tree/'etc/rc.jobs').read_bytes()==(ROOT/'p1/src/rc-device').read_bytes(),'unexpected NFC jobs')
    check(small.name=='root-device.apfs' and matches_image(tree,small) and
          not any(os.path.lexists(tree/'fw'/k) for k in ('raphael-oem-lift','raphael-hall.bin',
          'raphael-camera-front-ready','adsp.mdt','raphael-press.bin')),'unexpected NFC workload')
if __name__=='__main__':
    os.umask(0o077);v=verify();write_json(ROOT/'evidence/p1/nfc-inputs.json',v)
    print('NFC',v['address'],[(q['pin'],q['tile']) for q in v['pads']])
