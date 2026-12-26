"""Replay the real width selector and compare signed-off temporary boot inputs offline."""
from pathlib import Path
import argparse,hashlib,json,subprocess,tempfile
from snapshot import ROOT,PRIVATE,check
from pack_ram import S,P,unpack_xnup
from store_recovery import write_json
from ios_images import digest
from wifi_bands import LX,method

WIFI=S/'kernel/bsd/dev/hakios.wifi.c'
HARNESS=ROOT/'p1/tests/wifi_width.c'

def exercise():
    src=LX.read_text(); opts=WIFI.read_text()
    methods=method(opts,'uint32_t\nhakios_wifi_option(')
    for first in ('struct linuxkpi_ieee80211_channel *\nlinuxkpi_ieee80211_get_channel(',
                  'static const uint8_t *\nelement(','static void\nstation_width('):
        methods+=method(src,first)
    check('return hakios_wifi_option(name);' in (WIFI.parent/'hakios.lx.c').read_text() and
          src.count('radio->width > 20 ? 0xffff : ~(IEEE80211_HT_CAP_SUP_WIDTH_20_40 |')==2,
          'option forwarding or HT capabilities changed')
    with tempfile.TemporaryDirectory() as tmp:
        work=Path(tmp); exe=work/'check'
        (work/'methods.inc').write_text(methods)
        subprocess.run(['clang','-Wall','-Wextra','-Werror','-std=c11','-O1','-fsanitize=address,undefined',
            '-fno-sanitize-recover=all','-I',work,HARNESS,'-o',exe],check=True)
        cases=int(subprocess.check_output([exe]))
    check(cases==5979,'incomplete test matrix')
    return dict(cases=cases,synthetic=True,asan=True,ubsan=True,
        methods_sha256=hashlib.sha256(methods.encode()).hexdigest(),harness_sha256=digest(HARNESS),
        policies=['Raphael HT20 on 2.4 GHz','unchanged 5 GHz including 80 and 40 MHz',
                  'explicit global 20 MHz','explicit board override','non-Raphael default'],
        excluded=['radio behaviour','throughput','access point identity'])

if __name__=='__main__':
    r=exercise()
    write_json(ROOT/'evidence/p1/wifi-width-host.json',r)
    print(r)
