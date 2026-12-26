"""Compare the pre-fix response path to the current driver with a deterministic receive queue."""
from pathlib import Path
import hashlib,re,runpy,subprocess,tempfile
from snapshot import ROOT,check
from store_recovery import write_json
from ios_images import digest
from wifi_bands import LX,REF,method,S

def exercise():
    mlme=REF.parents[1]/'mac80211/mlme.c';s=mlme.read_text()
    auth=method(s,'static void ieee80211_rx_mgmt_auth(')
    assoc=method(s,'static void ieee80211_rx_mgmt_assoc_resp(')
    check('ifmgd->auth_data->done' in auth and 'expected_transaction' in auth and
          'if (!assoc_data)' in assoc and 'mgmt->bssid' in assoc,'upstream response ownership')
    src=LX.read_text()
    with tempfile.TemporaryDirectory() as t:
        d=Path(t)
        runpy.run_path(str(ROOT/'p1/scripts/check-series.py'))['replay'](d,107)
        old=(d/'wifi/lx/src/lx_80211.c').read_text()
        decl=re.search(r'enum \{ ANSWER_NONE, [^\n]*\};',src)[0]
        before=method(old,'static void\nmanagement_received(').replace('management_received(','old_received(')
        after=''.join(method(src,h) for h in ('static void\nstation_answer(','static void\nmanagement_received(',
             'static bool\nanswer_start(','static int\nanswer_wait('))
        check(src.count('!answer_start(radio, ANSWER_')==2 and
              src.count('answer = answer_wait(radio, 500);')==2,'unexpected response path')
        h=(S/'kernel/bsd/sys/hakios.sta.h').read_text()
        size=re.search(r'#define HAKIOS_STA_ELEMENTS_MOST\s+(\d+)',h)[1]
        code=(ROOT/'p1/tests/wifi_phase.c').read_text().replace('@DECL@',decl).replace('@SIZE@',size)
        code=code.replace('@METHODS@',before+after)
        p=d/'main.c';p.write_text(code)
        subprocess.run(['clang','-std=c11','-O1','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
            '-fno-sanitize-recover=all',p,'-o',d/'phase'],check=True)
        cases=int(subprocess.check_output([d/'phase']))
    check(cases==8192,'incomplete response matrix')
    return dict(asan=True,ubsan=True,synthetic=True,legacy_auth_replay_wakes_association=True,
        new_late_auth_ignored=True,first_reply_preserved=True,disconnect_wins=True,cases=cases,
        source_sha256=digest(LX),mlme_sha256=digest(mlme),harness_sha256=hashlib.sha256(code.encode()).hexdigest(),
        limits=['Does not identify which frame arrived on a past radio attempt or establish on-air delivery.'])
if __name__=='__main__':
    d=exercise();write_json(ROOT/'evidence/p1/wifi-phase-host.json',d);print(d)
