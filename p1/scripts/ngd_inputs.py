"""Check the NGD register branch against this phone, MiCode and Linux."""
from pathlib import Path
import os,re,subprocess,tempfile,json
from snapshot import ROOT,check
from pack_ram import P
from ios_images import digest
from store_recovery import write_json
import board_refs as refs,board_inputs as board
from wifi_sources import SHA,TAR
UP=P/'src/board-ref/linux-slim-7.0.14'
NGD='drivers/slimbus/qcom-ngd-ctrl.c'
MFD='drivers/mfd/wcd934x.c'
SOURCES={NGD:'4fb5693925d2773e03da30a780b6b3aad6d3ac41d13ea6b2efd5257c399d16c7',
         MFD:'39c7875e6e3f03bc9755d4f7d4f24071dbbd02f201507ec4112d81377a3a3cda'}

def linux():
    if not all((UP/n).is_file() for n in SOURCES):
        check(TAR.resolve()==TAR and digest(TAR)==SHA,'wrong Linux archive')
        with tempfile.TemporaryDirectory(dir=P/'tmp') as temp:
            subprocess.run(['tar','-xf',TAR,'-C',temp,'--strip-components','1',
                *('linux-7.0.14/'+n for n in SOURCES)],check=True)
            for n,h in SOURCES.items():
                src=Path(temp)/n;dst=UP/n
                check(src.resolve()==src and dst.resolve()==dst and digest(src)==h,'unexpected reference')
                if not dst.exists():
                    dst.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
                    with dst.open('xb') as f:f.write(src.read_bytes())
    check(all((UP/n).resolve()==UP/n and digest(UP/n)==h for n,h in SOURCES.items()),'wrong upstream input')
    return (UP/NGD).read_text()

def check_protocol():
    board.check_ngd()
    ref=json.loads((ROOT/'evidence/p1/slim-130.json').read_bytes())
    check(ref['orderly_shutdown'] and ref['level']==3 and ref['active_ack'] and ref['inactive_ack'] and
          ref['coverage']['entire_live_history'] and ref['board_manifest']==board.MANIFEST and
          ref['controller_status']==dict(valid=True,version=514,status=1036,cfg=0,logical_address_flag=False,writes=0),
          'missing reference measurement')
    up=linux()
    vendor=[refs.source(p).read_text() for p in ('drivers/slimbus/slim-msm-ngd.c','drivers/slimbus/slim-msm.h',
                                                'include/linux/slimbus/slimbus.h','drivers/slimbus/slim-msm.c')]
    reg,defs,api,impl=vendor
    for name,x in [('NGD_CFG',0),('NGD_STATUS',4),('NGD_RX_MSGQ_CFG',8),('NGD_INT_EN',16),('NGD_INT_STAT',20),
                ('NGD_INT_CLR',24),('NGD_TX_MSG',48),('NGD_RX_MSG',112)]:
        check(re.search(r'\b'+name+r'\s*=\s*'+hex(x)+',',reg),'unverified register '+name)
    for bit,name in enumerate(('RECFG_DONE','TX_NACKED_2','MSG_BUF_CONTE','MSG_TX_INVAL','IE_VE_CHG','DEV_ERR',
                                 'RX_MSG_RCVD','TX_MSG_SENT'),24):
        key='NGD_INT_'+name
        check(re.search(key+r'\s*=\s*1 << '+str(bit)+',',reg) and
              re.search(key+r'\s+BIT\('+str(bit)+r'\)',up),'unverified event '+name)
    mask=up.split('#define DEF_NGD_INT_MASK ',1)[1].split(')',1)[0]
    check(set(re.findall(r'NGD_INT_\w+',mask))=={'NGD_INT_'+n for n in ('TX_NACKED_2','MSG_BUF_CONTE',
          'MSG_TX_INVAL','IE_VE_CHG','DEV_ERR','RX_MSG_RCVD','TX_MSG_SENT')},'upstream event selection')
    def define(s,k,val):
        m=re.findall(r'^#define\s+'+k+r'\s+(\w+)\b',s,re.M)
        check(len(m)==1 and int(m[0],0)==val,'protocol value '+k)
    for k,v in [('SLIM_RX_MSGQ_TIMEOUT_VAL',65536),('SAT_MAGIC_LSB',217),('SAT_MAGIC_MSB',197),
                ('SAT_MSG_VER',1),('SAT_MSG_PROT',1)]:
        define(defs,k,v);define(up,k,v)
    define(reg,'SLIM_LA_MGR',255);define(api,'SLIM_MSG_MT_SRC_REFERRED_USER',6)
    define(defs,'SLIM_USR_MC_MASTER_CAPABILITY',0);define(defs,'SLIM_USR_MC_REPORT_SATELLITE',1)
    check('txn->rl--;' in reg and 'txn.rl = 8;' in reg and 'txn.len = 4;' in reg and
        'NGD_CFG_ENABLE' in reg and 'writel_relaxed(buf[i], dev->base + tx_reg + (i * 4))' in impl and
        '((l) | ((mt) << 5) | ((mc) << 8) | ((dt) << 15) | ((ad) << 16))' in defs,'wire layout')
    return dict(reference_trial=130,linux=SOURCES,micode=refs.REV,controller_revision=514,
        controller=1,memory_mapped=True,register_mode=True,dma=False,codec_access=False,
        satellite_report_bytes=7,mask=0xfe000000)

if __name__=='__main__':
    os.umask(0o077);d=check_protocol()
    write_json(ROOT/'evidence/p1/ngd-inputs.json',d);print(d)
