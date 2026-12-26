"""Bind the read-only PM8150B status decoder to the live DT and Xiaomi SMB5 driver."""
from pathlib import Path
import json,re
from snapshot import PRIVATE,ROOT,check
from ios_images import digest
import board_refs,board

def verify():
    pre=PRIVATE/'pre-p1';dt=pre/'live.dtb'
    check(digest(dt)==json.loads((pre/'snapshot.json').read_text())['files'][dt.name]['sha256'],'changed DT')
    tree=board.parse(dt.read_bytes())
    pmic='/soc/qcom,spmi@c440000/qcom,pm8150b@2';node=pmic+'/qcom,qpnp-smb5'
    check(board.cells(tree[pmic]['reg'])==[2,0] and tree[node]['compatible']==b'qcom,qpnp-smb5\0','charger identity')
    for child,addr in (('chgr',0x1000),('dcdc',0x1100)):
        check(board.cells(tree[node+'/qcom,%s@%x'%(child,addr)]['reg'])==[addr,0x100],'charger peripheral')
    files=['drivers/power/supply/qcom/smb5-'+n for n in ('reg.h','lib.c')]
    h,c=[board_refs.source(f).read_text() for f in files]
    defs={k:''.join(v.split()) for k,v in re.findall(r'^#define\s+(\w+)[ \t]+(.+)$',h,re.M)}
    for key,val in [('CHGR_BASE','0x1000'),('DCDC_BASE','0x1100'),('BATTERY_CHARGER_STATUS_1_REG','(CHGR_BASE+0x06)'),
        ('BATTERY_CHARGER_STATUS_MASK','GENMASK(2,0)'),('BATTERY_CHARGER_STATUS_7_REG','(CHGR_BASE+0x0D)'),
        ('BAT_TEMP_STATUS_HARD_LIMIT_MASK','GENMASK(3,2)'),('BAT_TEMP_STATUS_SOFT_LIMIT_MASK','GENMASK(5,4)'),
        ('POWER_PATH_STATUS_REG','(DCDC_BASE+0x0B)'),('USE_USBIN_BIT','BIT(4)'),('USE_DCIN_BIT','BIT(3)'),
        ('VALID_INPUT_POWER_SOURCE_STS_BIT','BIT(0)')]:
        check(defs.get(key)==val,'SMB5 field '+key)
    stages=['INHIBIT','TRICKLE','PRE','FULLON','TAPER','TERMINATE','PAUSE','DISABLE']
    phases=re.findall(r'(\w+)_CHARGE\b',h.split('#define BATTERY_CHARGER_STATUS_MASK')[1].split('};')[0])
    check(phases==stages and 'INHIBIT_CHARGE = 0' in h and 'int smblib_get_prop_batt_status(' in c and
          '(stat & USE_USBIN_BIT) &&' in c and '(stat & VALID_INPUT_POWER_SOURCE_STS_BIT)' in c,'charger phase order or source')
    report=dict(observer_only=True,pmic='PM8150B',observed_dt=True,phases=stages,source=board_refs.REV,
        verified_blobs={n:board_refs.FILES[n] for n in files})
    (ROOT/'evidence/p1/smb5-inputs.json').write_text(json.dumps(report,indent=2)+'\n')
    return report
if __name__=='__main__':print(verify())
