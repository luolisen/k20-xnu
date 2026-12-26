"""Replay the real WCN3990 host power selection with a stub WMI transport."""
from pathlib import Path
import hashlib,re,subprocess,tempfile
from snapshot import ROOT,check
from store_recovery import write_json
from ios_images import digest
from wifi_bands import REF,H,LX,MAC,method

def exercise():
    app=LX.read_text()
    linux=REF.parents[2]
    conf=linux/'include/net/mac80211.h'
    init=linux/'net/mac80211/link.c'
    iface=linux/'net/mac80211/iface.c'
    kpi=H/'mac80211.h'
    # The LinuxKPI struct contains nested types and comments. Check the actual field.
    field=re.search(r'^\s*(int\s+txpower;)',kpi.read_text(),re.M)
    check(field and 'int txpower;' in conf.read_text() and 'INT_MIN means not configured' in conf.read_text() and
        'link_conf->txpower = INT_MIN;' in init.read_text() and 'BSS_CHANGED_TXPOWER' in iface.read_text(),
        'unexpected kernel power ABI')
    start=app.index('_Static_assert(sizeof(vif->bss_conf.txpower)')
    actual=app[start:app.index('#endif',start)]
    check(app.index('radio->vif_memory = kzalloc(')<start<app.index('radio->ops->add_interface(hw, vif);'),
        'vif initialisation out of order')
    mac=MAC.read_text()
    check('arvif->txpower = vif->bss_conf.txpower;' in mac and
          'arg.channel.max_power = chandef->chan->max_power * 2;' in mac and
          'arg.channel.max_reg_power = chandef->chan->max_reg_power * 2;' in mac,
          'unexpected ath10k channel/power handoff')
    c=(ROOT/'p1/tests/wifi_power.c').read_text().replace('@FIELD@',field[1]).replace('@INIT@',actual)
    for name,header in [('SETUP','static int ath10k_mac_txpower_setup('),
                        ('RECALC','static int ath10k_mac_txpower_recalc(')]:
        c=c.replace('@'+name+'@',method(mac,header))
    c=c.replace('@AUTH@',method(app,'static void\np1_auth_status('))
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);p=d/'check.c';p.write_text(c)
        subprocess.run(['clang','-O1','-std=c11','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
             '-fno-sanitize-recover=all',p,'-o',d/'check'],check=True)
        n=int(subprocess.check_output([d/'check']))
    check(n==2048,'unexpected frame matrix')
    return dict(mock_transport=True,asan=True,ubsan=True,legacy_wmi_limit_half_dbm=[0,0],
        unconfigured_wmi_limit_requests=0,default_unconfigured_with_and_without_tracing=True,
        auth_cases=n,explicit_zero_distinct=True,
        channel_and_sar_logic_unmodified=True,harness_sha256=hashlib.sha256(c.encode()).hexdigest(),
        inputs={key:digest(p) for key,p in [('upstream',conf),('link',init),('iface',iface),
            ('linuxkpi',kpi),('ath10k',MAC),('station',LX)]},
        limits=['Exercises driver calls with simulated values. No RF output, SAR, or reachability measurement.'])

if __name__=='__main__':
    d=exercise();write_json(ROOT/'evidence/p1/wifi-power-host.json',d);print(d)
