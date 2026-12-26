"""Match the mono output against the bound amplifier and exercise the actual guard."""
import json,os,re,subprocess,tempfile
from pathlib import Path
import tfa_inputs as tfa
from snapshot import PRIVATE,ROOT,check
from store_recovery import write_json
from board import parse
from ios_images import digest
from pack_ram import S
import board_refs as refs
from field_link import continuous

def route():
    cfg=tfa.verify()
    path=PRIVATE/'pre-p1/live.dtb'
    check(digest(path)==json.loads((path.parent/'snapshot.json').read_bytes())['files'][path.name]['sha256'],'different DT')
    dt=parse(path.read_bytes())
    amps=[k for k,v in dt.items() if b'nxp,tfa98xx' in v.get('compatible',b'').split(b'\0') and
          v.get('status',b'okay').strip(b'\0') in (b'ok',b'okay')]
    check(amps==['/soc/i2c@884000/tfa98xx@34'],'speaker count differs from the bound handset')
    h=refs.source(tfa.REF+'inc/tfa9874_tfafieldnames.h').read_text()
    for name,v in [('TDMSPKE','2300'),('TDMSPKS','2603'),('TDMSLOTS','2103'),('TDMSLLN','2144')]:
        check(re.search(r'TFA9874_BF_'+name+r'\s*=\s*0x'+v+r',',h),'different register map')
    entries=tfa.decode(tfa.IMAGE.read_bytes())
    check([(m,v) for r,m,v in entries if r==0x26 and m&15]==[(15,0)],'slot mismatch')
    p=PRIVATE/'observations/120/log'
    text,coverage=continuous(sorted(p.glob('live-*.log'),key=lambda p:int(p.stem[5:])))
    rows=[(int(r,0),int(v,0)) for r,v in re.findall(r'^tfa9874: prepared route reg=(\w+) value=(\w+)$',text,re.M)]
    regs=[0,1,2,0x20,0x21,0x22,0x23,0x26,0x61]
    starts=text.count('sound: raphael media amplifier started; physical sound unconfirmed')
    check(starts and [r for r,v in rows]==regs*starts,'ambiguous route readback')
    for j in range(starts):
        d=dict(rows[9*j:9*j+9])
        check(d[0x23]&3==1 and d[0x26]&15==0 and d[0x21]&15==1 and (d[0x21]>>4)&31==31,
              'expected single speaker sink on slot 0 with two 32-bit slots')
    return dict(trial=120,starts=starts,route_readbacks=starts,enabled_tfa_devices=len(amps),
        slot=0,slots=2,slot_bits=32,reference_revision=cfg['xiaomi_source'],profile=cfg['profile'],
        input_sha256=coverage['analysed_sha256'],acoustic_channel_isolation_measured=False)

def exercise():
    dev=S/'kernel/bsd/dev'
    f=dev/'hakios.sound.c'
    c=f.read_text()
    a=c[c.index('static uint32_t\nraphael_gain('):c.index('/* tenths of a dB as text')]
    a+=c[c.index('static uint64_t raphael_distinct'):c.index('/* A period from the ring')]
    check(c.count('{ PCM_CHANNEL_FL, PCM_CHANNEL_FR }')==2 and
          'if (raphael) raphael_fold(samples, n);\n\thakios_guard_process(samples, PERIOD_FRAMES);\n\tif (raphael) raphael_limit(samples, PERIOD_FRAMES, raphael_pcm_gain);' in c,
          'wrong routing or speaker protection order')
    test=ROOT/'p1/tests/speaker-mix.c'
    src='#include <stdint.h>\n#include <stdbool.h>\n#include <sys/hakios.audio.h>\nstatic unsigned below;\n'+a+test.read_text()
    with tempfile.TemporaryDirectory() as work:
        work=Path(work);(work/'sys').mkdir()
        (work/'sys/hakios.audio.h').write_bytes((S/'kernel/bsd/sys/hakios.audio.h').read_bytes())
        (work/'speaker.c').write_text(src)
        subprocess.run(['clang','-std=gnu11','-O2','-g','-Wall','-Wextra','-Werror','-DKERNEL=1',
            '-fsanitize=address,undefined','-fno-sanitize-recover=all','-I',work,work/'speaker.c',dev/'hakios.guard.c',
            '-o',work/'test'],check=True)
        n,l,r,lr=map(int,subprocess.check_output([work/'test'],timeout=30).split())
    check(n==458752 and l==r>0 and 3*l<lr<5*l,'asymmetric or silent solo channel')
    return dict(pairs_and_swaps=n,left_only_energy=l,right_only_energy=r,identical_input_energy=lr,
        postmix_unequal_slots=0,attenuation_eighths_db=240,guard_unmodified=True,hard_cap_4096=True,
        mute_zero=True,asan=True,ubsan=True,host_only=True,sources={x.name:digest(x) for x in
        (f,dev/'hakios.guard.c',S/'kernel/bsd/sys/hakios.audio.h',test)})
if __name__=='__main__':
    os.umask(0o077)
    d=dict(physical_route=route(),host=exercise())
    write_json(ROOT/'evidence/p1/speaker-fold-097.json',d)
    print(d)
