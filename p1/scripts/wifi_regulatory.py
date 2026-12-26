"""Exercise Raphael's pre-registration callback against the pinned ath tables, offline."""
from pathlib import Path
import hashlib,re,subprocess,tempfile
from snapshot import ROOT,check
from ios_images import digest
from store_recovery import write_json
from wifi_bands import LX,MAC,REF,H,method

def exercise():
    cfg=(H/'cfg80211.h').read_text();nl=(H.parent/'linux/nl80211.h').read_text()
    ieee=(H.parent/'linux/ieee80211.h').read_text()
    reg=(H/'regulatory.h').read_text()
    mac=MAC.read_text();ath=MAC.parent.parent/'regd.c';rad=ath.read_text();lx=LX.read_text()
    check('wiphy_apply_custom_regulatory(wiphy, regd);' in rad and
          'return &ath_world_regdom_64;' in method(rad,'static const struct ieee80211_regdomain *ath_default_world_regdomain(')
          and 'lx_ath_apply_custom(wiphy, regd);' in cfg and
          'handle_channel_custom(' in (REF.parent/'reg.c').read_text() and
          mac.index('ath_regd_init(')<mac.index('ieee80211_register_hw(') and
          'ch->max_reg_power = channel->max_reg_power * 2;' in mac,'regulatory path changed')
    def decl(src,name):
        i=src.index(name+' {')
        return src[i:src.index(';',src.index('\n}',i))+1]+'\n'
    def macro(src,name):
        return re.search(r'^#define\s+'+name+r'\(.*$',src,re.M)[0]+'\n'
    body=''.join(decl(nl,'enum '+k) for k in ('nl80211_band','nl80211_dfs_state','nl80211_reg_rule_flags'))
    body+=''.join(decl(cfg,k) for k in ('enum ieee80211_channel_flags','enum cfg80211_regulatory',
        'struct linuxkpi_ieee80211_channel','struct ieee80211_reg_rule','struct linuxkpi_ieee80211_regdomain'))
    for t,pat in [(nl,'NL80211_RRF_NO_HT40'),(cfg,'IEEE80211_CHAN_NO_HT40')]:
        body+=re.search(r'^#define\s+'+pat+r'\s+.+$',t,re.M)[0]+'\n'
    body+=macro(ieee,'MHZ_TO_KHZ')+macro(ieee,'DBI_TO_MBI')
    body+=reg[reg.index('#define\tREG_RULE'):reg.index('#endif',reg.index('#define\tREG_RULE'))]
    body+=mac[mac.index('#define CHAN2G('):mac.index('struct ath10k *ath10k_mac_create(')]
    body+=rad[rad.index('#define ATH_2GHZ_CH01_11'):rad.index('/* Can be used for:')]
    body+=decl(rad,'static const struct ieee80211_regdomain ath_world_regdom_64 =')
    methods=method(lx,'static void\nlx_ath_channel(')+method(lx,'void\nlx_ath_apply_custom(')
    methods+=method(cfg,'static __inline void\nwiphy_apply_custom_regulatory(')
    code=(ROOT/'p1/tests/wifi_regulatory.c').read_text().replace('@TABLES@',body).replace('@METHODS@',methods)
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);p=d/'main.c';p.write_text(code)
        subprocess.run(['clang','-O1','-std=c11','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
            '-fno-sanitize-recover=all',p,'-o',d/'check'],check=True)
        vals=list(map(int,subprocess.check_output([d/'check']).split()))
    check(vals==[41,11,14,8192],'wrong channel matrix')
    return dict(driver_channels=vals[0],usable_by_band=vals[1:3],synthetic_cases=vals[3],asan=True,ubsan=True,
        harness_sha256=hashlib.sha256(code.encode()).hexdigest(),
        inputs={name:digest(p) for name,p in [('ath',ath),('linux',REF.parent/'reg.c'),('station',LX),
            ('mac',MAC),('cfg',H/'cfg80211.h'),('rules',H/'regulatory.h'),('nl',H.parent/'linux/nl80211.h'),
            ('ieee',H.parent/'linux/ieee80211.h')]},
        limits=['Pre-registration software checks only. The firmware and radio are not exercised.'])
if __name__=='__main__':
    d=exercise();write_json(ROOT/'evidence/p1/wifi-regulatory-host.json',d);print(d)
