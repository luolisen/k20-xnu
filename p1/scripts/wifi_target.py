"""Compile the live join selector with deterministic scan order and restart events."""
import hashlib,re,runpy,subprocess,tempfile
from pathlib import Path
from snapshot import check,ROOT
from ios_images import digest
from wifi_bands import LX,S,method
from store_recovery import write_json

def exercise():
    src=LX.read_text()
    header=(S/'kernel/bsd/sys/hakios.sta.h').read_text()
    size=re.search(r'#define HAKIOS_STA_ELEMENTS_MOST\s+(\d+)',header)[1]
    check('all zero: the access point of that name heard best' in header and
          'memcpy(what->bssid, asked->bssid' in (S/'kernel/bsd/dev/hakios.apple80211.c').read_text(),'BSSID convention')
    join=method(src,'static int\nstation_join(')
    check(join.count('station_select(radio, what, generation)')==1 and
          join.index('station_select(')<join.index('protection(target,') and
          'station_scan(' not in join,'unexpected selection sequence')
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        runpy.run_path(str(ROOT/'p1/scripts/check-series.py'))['replay'](d,110)
        before=method((d/'wifi/lx/src/lx_80211.c').read_text(),'static void\nheard(').replace('heard(','old_heard(',1)
        methods=''.join(method(src,h) for h in ('static const uint8_t *\nelement(','static bool\nradio_restarting(','static void\nheard('))
        structs=''.join(method(src,n).strip()+';\n' for n in ('struct lx_target {','struct lx_heard {'))
        code=(ROOT/'p1/tests/wifi_target.c').read_text().replace('@STRUCTS@',structs).replace('@SIZE@',size)
        code=code.replace('@METHODS@',methods+before).replace('@SELECT@',method(src,'static int\nstation_select('))
        path=d/'target.c';path.write_text(code)
        subprocess.run(['clang','-O1','-Wall','-Wextra','-Werror','-std=c11','-fsanitize=address,undefined',
            '-fno-sanitize-recover=all',path,'-o',d/'run'],check=True)
        count=int(subprocess.check_output([d/'run']))
    check(count==2048,'missing selection cases')
    return dict(source_sha256=digest(LX),harness_sha256=hashlib.sha256(code.encode()).hexdigest(),
                asan=True,ubsan=True,cases=count,synthetic=True,legacy_late_replacement=True,
                directed_and_wildcard=True,restart_aborted=True,rssi_after_join=True,
                limits=['Simulated frame order. No identification of a past hotspot or claim about actual roaming.'])
if __name__=='__main__':
    v=exercise();write_json(ROOT/'evidence/p1/wifi-target-host.json',v);print(v)
