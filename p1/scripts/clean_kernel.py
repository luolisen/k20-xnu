#!/usr/bin/env python3
"""Build a fresh kernel from the pinned Git objects and the numbered P1 series.
Reuse the prepared SDK, build tools and verified Wi-Fi object only. No phone I/O.
"""
import argparse, hashlib, json, os, re, runpy, shlex, shutil, struct, subprocess, tempfile
from pathlib import Path
from snapshot import ROOT,check
from pack_ram import S,P
from ios_images import digest
from store_recovery import write_json
import store_package

series = runpy.run_path(str(ROOT/'p1/scripts/check-series.py'))
BASE = series['BASE']
def uuid_location(raw):
    check(len(raw)>=32 and struct.unpack_from('<II',raw)==(0xfeedfacf,0x100000c),'not Mach-O arm64')
    n, length=struct.unpack_from('<II',raw,16)
    at=32
    end=32+length
    check(n>0 and n<=length//8 and end<=len(raw),'invalid load command block')
    found=[]
    for _ in range(n):
        check(at+8<=end,'short load command')
        cmd,size=struct.unpack_from('<II',raw,at)
        check(size>=8 and not size%8 and at+size<=end,'bad load command length')
        if cmd==0x1b:
            check(size==24,'malformed LC_UUID')
            found.append(at+8)
        at+=size
    check(at==end and len(found)==1,'expected unique LC_UUID')
    return found[0]

def compare_images(reference,rebuilt):
    original,current=reference.read_bytes(),rebuilt.read_bytes()
    x,y=uuid_location(original),uuid_location(current)
    identical=original==current
    same=x==y and original[:x]==current[:y] and original[x+16:]==current[y+16:]
    return dict(byte_identical=identical,equal_outside_lc_uuid=same,only_uuid_differs=same and not identical,
                uuid_offset=x if x==y else None,uuid_length=16,
                differing_bytes=(sum(i!=j for i,j in zip(original[x:x+16],current[y:y+16])) if same else None))

def version_inputs(kernel):
    matches = set(re.findall(rb'Darwin Kernel Version 22[.]5[.]0: ([^;\0]{8,80}); ([^:\0]{1,80}):([^\0\n]{5,160})\0',kernel.read_bytes()))
    check(len(matches)==1, 'expected one consistent Darwin version')
    dt, builder, obj = [i.decode('ascii') for i in matches.pop()]
    check(builder==subprocess.check_output(['whoami'],text=True).strip() and
          re.fullmatch(r'[a-zA-Z0-9 :+_-]+',dt) and obj=='kernel/BUILD/obj/DEVELOPMENT_ARM64_BCM2837',
          'build metadata does not match this host')
    return dict(KERNEL_BUILD_DATE=dt,KERNEL_BUILD_OBJROOT=obj)

def wifi_input(stop):
    # Do not rebuild an older package against a newer LinuxKPI object.
    wanted=('d290349a68f2a159670bed0ea05d058c05b0ab2035702b411dabc77871ed1465' if stop<96 else
            'da09fc4575aee9b784abdf9c0c566b463effb18d41962b71c5483b292449894b' if stop<99 else
            '6c8780bc7a15c36927452dc89de0d6432c5aa9b45849b4aaa62bb15747b4c27e' if stop<100 else
            '0fab63c20e70e898eb37e1777249ca0097628b17ef11f3d3088cbca60a59ca5e' if stop<103 else
            'd79586429e8698be488b065b884f27d6371486e771e2ec1fcc5800224c7e9e34' if stop<105 else
            '9510b9b17a4884a4f70d052557847830bf6547f462834fd2042c8a568e35bd37' if stop<106 else
            '051fca77808a4c63ae799c55ac001ffbee6e9b98b41e3883853e404df32c69ad' if stop<107 else
            '956e00ca96cafc25c9a724027cd2c86263e557cde5395276add5f623cc8abdde' if stop<108 else
            'c80ce7efed064ac9199a2d5092551161b2cd81c088dfaf7447a1db632d07f04c' if stop<111 else
            'c3e8ccfa361a45893238516d4edb28940be30d323f9c90cefe804513ee22c56d' if stop<114 else
            '59be80d7d3cf797f9cefe16c25ee3d495012170b3750a001f08a0680b0c1dc06')
    for f in [P/'out/rebuild/wifi-inputs'/wanted/'ath10k.o',S/'xnu-deps/build/ath10k/out/ath10k.o']:
        if f.is_file() and f.resolve()==f and digest(f)==wanted:return f
    raise RuntimeError('missing verified wireless input '+wanted)

def install_includes(dest,stop):
    for folder,names in [('kernel/bsd/dev',('p1-hall.inc','p1-gsi.inc','p1-position.h','p1-lift.inc','p1-lift-gates.inc','p1-stroke.h','p1-pilot.inc','p1-wake.inc','p1-oem-pwm.inc','p1-travel.h','p1-travel.inc','p1-front-position.h','p1-front-preview.inc','p1-front-press.h','p1-front-watch.inc','p1-wave.inc','p1-field.inc','p1-loopback.inc','p1-hall-watch.inc','p1-ring.h','p1-channels.inc','p1-ipa-data.inc','p1-registration.h','p1-pdc.h','p1-pdc.inc','p1-pdc-watch.inc','p1-input-owner.h','p1-packet.h','p1-rssi.h','p1-join.h','p1-slim.inc','p1-ngd.inc','p1-tavil.inc','p1-codec-reset.inc','p1-codec-vote.inc','p1-wcd.inc','p1-tavil-tables.h','p1-tavil-tx.h','p1-pcm.inc','p1-amic.inc','p1-mic-device.inc','p1-mic-ring.h','p1-rsn-audit.h','p1-nfc.inc','p1-nci.inc','p1-nq-power.inc','p1-nq-poll.inc','p1-nci-state.h','p1-slpi-layout.h','p1-slpi-image.h','p1-slpi-survey.inc','p1-slpi-start.inc','p1-slpi-proxy.inc','p1-slpi-memory.h','p1-ssc-wire.h','p1-ssc-client.inc','p1-srpc-layout.h','p1-srpc-wire.h','p1-srpc-dma.inc','p1-srpc-client.inc','p1-sreg.h','p1-sfile.h','p1-sfile-service.inc','p1-motion.h','p1-motion-report.h','p1-motion-kernel.inc','p1-dsp-pair.h','p1-sensor-edge.c','p1-light.h','p1-light-kernel.inc','p1-loc-wire.h','p1-loc.inc','p1-loc-extra.h','p1-loc-batch.h','p1-gnss.h','p1-gnss.inc','p1-erm-imu.h','p1-erm-sensor.inc','p1-erm-worker.inc')),
                         ('kernel/osfmk/arm64',('p1-power.h',)),('xnuloader',series['COPY'])]:
        for name in names:
            source=ROOT/'p1/src'/name
            if name in ('p1-front-press.h','p1-front-watch.inc') and stop<132:continue
            if name=='p1-front-watch.inc' and 132<=stop<134:source=ROOT/'p1/src/versions/133'/name
            if name in ('p1-pdc.h','p1-pdc.inc') and stop<67:continue
            if name=='p1-pdc-watch.inc' and stop<78:continue
            if name=='p1-input-owner.h' and stop<88:continue
            if name=='p1-packet.h' and stop<90:continue
            if name=='p1-rssi.h' and stop<93:continue
            if name=='p1-join.h' and stop<98:continue
            if name in ('p1-front-position.h','p1-front-preview.inc') and stop<124:continue
            if (name=='p1-travel.inc' and 126<=stop<137 or name=='p1-hall.inc' and 122<=stop<137 or
                name=='p1-front-preview.inc' and 124<=stop<137):source=ROOT/'p1/src/versions/136'/name
            if name in ('p1-front-position.h','p1-travel.inc') and 124<=stop<126:source=ROOT/'p1/src/versions/125'/name
            if name in ('p1-position.h','p1-lift.inc','p1-oem-pwm.inc','p1-travel.inc') and stop<124:source=ROOT/'p1/src/versions/123'/name
            if name in ('p1-travel.h','p1-travel.inc') and stop<122:continue
            if name in ('p1-travel.h','p1-travel.inc','p1-oem-pwm.inc','p1-lift-gates.inc') and stop<123:source=ROOT/'p1/src/versions/122'/name
            if name=='p1-hall.inc' and stop<122:source=ROOT/'p1/src/versions/121'/name
            if name=='p1-oem-pwm.inc' and stop<121:continue
            if name=='p1-wake.inc' and stop<120:continue
            if name=='p1-pilot.inc' and stop<120:source=ROOT/'p1/src/versions/119'/name
            if name=='p1-hall-watch.inc' and stop<118:continue
            if name in ('p1-mic-device.inc','p1-mic-ring.h') and stop<141:continue
            if name in ('p1-loc-wire.h','p1-loc.inc') and stop in (172,173,174):source=ROOT/'p1/src/versions'/str(stop)/name
            if name in ('p1-loc-wire.h','p1-loc.inc') and stop==171:source=ROOT/'p1/src/versions/171'/name
            if name in ('p1-loc-wire.h','p1-loc.inc') and stop==170:source=ROOT/'p1/src/versions/170'/name
            if name in ('p1-loc-wire.h','p1-loc.inc') and 166<=stop<=169:source=ROOT/'p1/src/versions/169'/name
            if name in ('p1-loc-wire.h','p1-loc.inc') and stop==165:source=ROOT/'p1/src/versions/165'/name
            if name=='p1-loc-extra.h' and 164<=stop<=165:source=ROOT/'p1/src/versions/165'/name
            if name.startswith('p1-erm-') and stop<167:continue
            if name in ('p1-gnss.h','p1-gnss.inc') and stop<177:continue
            if name in ('p1-loc-wire.h','p1-loc.inc') and 175<=stop<=176:source=ROOT/'p1/src/versions/176'/name
            if name in ('p1-loc-wire.h','p1-loc.inc') and 177<=stop<=179:source=ROOT/'p1/src/versions/178'/name
            if name in ('p1-loc-wire.h','p1-loc.inc') and stop==180:source=ROOT/'p1/src/versions/180'/name
            if name in ('p1-loc-wire.h','p1-loc.inc') and stop==181:source=ROOT/'p1/src/versions/181'/name
            if name in ('p1-loc-wire.h','p1-loc.inc') and stop==182:source=ROOT/'p1/src/versions/182'/name
            if name=='p1-loc-batch.h' and stop<165:continue
            if name in ('p1-loc-wire.h','p1-loc.inc') and stop==164:source=ROOT/'p1/src/versions/164'/name
            if name=='p1-loc-extra.h' and stop<164:continue
            if name in ('p1-loc-wire.h','p1-loc.inc') and stop<163:continue
            if name in ('p1-loc-wire.h','p1-loc.inc') and stop==163:source=ROOT/'p1/src/versions/163'/name
            if name in ('p1-light.h','p1-light-kernel.inc') and stop<162:continue
            if name=='p1-nfc.inc' and stop<144:continue
            if name=='p1-nfc.inc' and stop==144:source=ROOT/'p1/src/versions/144'/name
            if name=='p1-nci.inc' and stop<145:continue
            if name=='p1-nci.inc' and stop==145:source=ROOT/'p1/src/versions/145'/name
            if name=='p1-nq-power.inc' and stop<146:continue
            if name in ('p1-nci.inc','p1-nq-power.inc') and stop==146:source=ROOT/'p1/src/versions/146'/name
            if name=='p1-nq-poll.inc' and stop<147:continue
            if name=='p1-nci-state.h' and stop<184:continue
            if name in ('p1-nci.inc','p1-nq-poll.inc') and 147<=stop<184:
                source=ROOT/'p1/src/versions/183'/name
            if name in ('p1-dsp-pair.h','p1-sensor-edge.c') and stop<159:continue
            if 161<=stop<=175 and name in ('p1-sensor-edge.c','p1-slpi-survey.inc'):
                source=ROOT/'p1/src/versions/175'/name
            if stop<=160 and name in ('p1-sensor-edge.c','p1-slpi-start.inc','p1-slpi-survey.inc','p1-motion-kernel.inc'):
                source=ROOT/'p1/src/versions/160'/name
            if stop<160 and name in ('p1-sensor-edge.c','p1-ssc-client.inc','p1-slpi-start.inc','p1-slpi-survey.inc'):
                source=ROOT/'p1/src/versions/159'/name
            if 150<=stop<=158 and name in ('p1-motion-kernel.inc','p1-slpi-survey.inc','p1-srpc-client.inc','p1-srpc-dma.inc'):source=ROOT/'p1/src/versions/158'/name
            if name in ('p1-slpi-layout.h', 'p1-slpi-image.h', 'p1-slpi-survey.inc') and stop<150:continue
            if name in ('p1-slpi-start.inc', 'p1-slpi-proxy.inc', 'p1-slpi-memory.h') and stop<152:continue
            if name in ('p1-ssc-wire.h','p1-ssc-client.inc') and stop<153:continue
            if name in ('p1-srpc-layout.h','p1-srpc-wire.h','p1-srpc-dma.inc','p1-srpc-client.inc') and stop<154:continue
            if name in ('p1-slpi-start.inc','p1-slpi-survey.inc') and stop==153:source=ROOT/'p1/src/versions/153'/name
            if name in ('p1-sreg.h','p1-sfile.h','p1-sfile-service.inc') and stop<155:continue
            if name in ('p1-motion.h', 'p1-motion-report.h', 'p1-motion-kernel.inc') and stop<156:continue
            if 156<=stop<=157 and name in ('p1-slpi-start.inc','p1-motion.h','p1-motion-kernel.inc','p1-slpi-survey.inc','p1-ssc-client.inc','p1-ssc-wire.h'):source=ROOT/'p1/src/versions/157'/name
            if stop==156 and name in ('p1-slpi-survey.inc','p1-ssc-wire.h','p1-ssc-client.inc','p1-motion.h','p1-motion-report.h','p1-motion-kernel.inc'):source=ROOT/'p1/src/versions/156'/name
            if name in ('p1-sfile-service.inc', 'p1-sfile.h', 'p1-slpi-start.inc', 'p1-slpi-survey.inc', 'p1-ssc-client.inc', 'p1-ssc-wire.h') and stop==155:source=ROOT/'p1/src/versions/155'/name
            if name in ('p1-ssc-wire.h','p1-ssc-client.inc') and 153<=stop<155:source=ROOT/'p1/src/versions/155'/name
            if name in ('p1-slpi-start.inc','p1-slpi-survey.inc','p1-srpc-client.inc','p1-srpc-dma.inc','p1-srpc-wire.h') and stop==154:source=ROOT/'p1/src/versions/154'/name
            if name in ('p1-slpi-start.inc','p1-slpi-survey.inc') and stop==152:source=ROOT/'p1/src/versions/152'/name
            if name=='p1-slpi-survey.inc' and 150<=stop<152:source=ROOT/'p1/src/versions/151'/name
            if name=='p1-codec-vote.inc' and 144<=stop<=148:source=ROOT/'p1/src/versions/148'/name
            if stop==143 and name in ('p1-slim.inc','p1-ngd.inc','p1-tavil.inc','p1-codec-reset.inc','p1-codec-vote.inc','p1-wcd.inc','p1-pcm.inc','p1-amic.inc','p1-mic-device.inc'):
                source=ROOT/'p1/src/versions/143'/name
            if stop==142 and name in ('p1-slim.inc','p1-ngd.inc','p1-tavil.inc','p1-codec-reset.inc','p1-codec-vote.inc','p1-wcd.inc','p1-pcm.inc','p1-amic.inc','p1-mic-device.inc'):
                source=ROOT/'p1/src/versions/142'/name
            if stop==141 and name in ('p1-slim.inc','p1-ngd.inc','p1-tavil.inc','p1-codec-reset.inc','p1-codec-vote.inc','p1-wcd.inc','p1-pcm.inc','p1-amic.inc','p1-mic-device.inc'):
                source=ROOT/'p1/src/versions/141'/name
            if stop in (139,140) and name in ('p1-slim.inc','p1-ngd.inc','p1-tavil.inc','p1-codec-reset.inc','p1-codec-vote.inc','p1-wcd.inc','p1-pcm.inc','p1-amic.inc'):
                source=ROOT/'p1/src/versions/140'/name
            if stop==139 and name=='p1-wcd.inc':source=ROOT/'p1/src/versions/139'/name
            if name in ('p1-tavil-tx.h','p1-pcm.inc','p1-amic.inc') and stop<139:continue
            if stop==138 and name in ('p1-slim.inc','p1-ngd.inc','p1-tavil.inc','p1-codec-reset.inc','p1-codec-vote.inc','p1-wcd.inc'):
                source=ROOT/'p1/src/versions/138'/name
            if name in ('p1-wcd.inc','p1-tavil-tables.h') and stop<138:continue
            if name in ('p1-slim.inc','p1-ngd.inc','p1-tavil.inc','p1-codec-reset.inc','p1-codec-vote.inc') and stop<138:
                source=ROOT/'p1/src/versions/137'/name
            if name=='p1-slim.inc' and stop<101:continue
            if name=='p1-rsn-audit.h' and stop<104:continue
            if name=='p1-tavil.inc' and stop<110:continue
            if name in ('p1-codec-reset.inc','p1-codec-vote.inc') and stop<113:continue
            if name=='p1-codec-vote.inc' and 113<=stop<115:source=ROOT/'p1/src/versions/113'/name
            if name in ('p1-slim.inc','p1-ngd.inc','p1-tavil.inc') and stop==112:source=ROOT/'p1/src/versions/112'/name
            if name in ('p1-slim.inc','p1-ngd.inc','p1-tavil.inc') and 110<=stop<112:source=ROOT/'p1/src/versions/110'/name
            if name in ('p1-slim.inc','p1-ngd.inc') and stop==109:source=ROOT/'p1/src/versions/109'/name
            if name=='p1-ngd.inc' and stop<109:continue
            if name=='p1-slim.inc' and 102<=stop<109:source=ROOT/'p1/src/versions/102'/name
            if name=='p1-slim.inc' and stop==101:source=ROOT/'p1/src/versions/101'/name
            if name in ('p1-pdc.h','p1-pdc.inc') and stop<78:source=ROOT/'p1/src/versions/076'/name
            if name=='p1-ring.h' and stop<=57:source=ROOT/'p1/src/versions/057'/name
            if name=='p1-ipa-data.inc' and stop==56:source=ROOT/'p1/src/versions/056'/name
            if name=='p1-registration.h' and stop<=64:source=ROOT/'p1/src/versions/064'/name
            check(source.resolve()==source and not (dest/folder/name).exists(),'include file collision')
            shutil.copyfile(source,dest/folder/name)

def tree(dest,stop):
    check(dest.resolve()==dest and not dest.exists(),'clean output directory required')
    dest.mkdir(mode=0o700)
    with tempfile.TemporaryFile(dir=dest) as stream:
        subprocess.run(['git','-C',S,'archive',BASE,'kernel','components','scripts','tools','xnu-env.sh','xnu-build.sh','xnuloader','xnu','wifi','userland'],stdout=stream,check=True)
        stream.seek(0)
        subprocess.run(['/usr/bin/tar','-xf','-','-C',dest],stdin=stream,check=True)
    check(not (dest/'kernel/BUILD').exists() and not (dest/'build').exists(),'pre-existing build products')
    with tempfile.TemporaryDirectory(dir=dest) as work:
        overlays, touched=series['replay'](Path(work),stop)
        check(len(overlays)==stop,'missing patch')
        for name in sorted(touched):
            if name.startswith('xnu-deps/'): continue
            target=dest/name
            check(target.resolve()==target and target.is_file(),'invalid patched file '+name)
            shutil.copyfile(Path(work)/name,target)
    install_includes(dest,stop)
    # __FILE__ is present in hundreds of kernel assertions. Reproduce the
    # original path at compile time without editing a single linked byte.
    # Clang sanitizer location records bypass -ffile-prefix-map. Give the
    # frontend the canonical source name with a VFS redirect to the clean
    # tree. Do not redirect output paths or build scripts into the live tree.
    overlay=dest/'source-overlay.json'
    overlay.write_text(json.dumps({'version':0,'use-external-names':False,'roots':[
        {'type':'directory-remap','name':str(S/'kernel'),'external-contents':str(dest/'kernel')}]}))
    deps=dest/'xnu-deps'
    host=deps/'host/bin'
    host.mkdir(parents=True)
    for folder,exclude in ((deps,'host'),(deps/'host','bin'),(host,None)):
        src=S/folder.relative_to(dest)
        for tool in src.iterdir():
            if tool.name==exclude or (folder==deps and tool.name=='build'):continue
            dst=folder/tool.name
            if folder==host and tool.name in ('xnu-clang','xnu-clang++'):
                args=[str(tool),'-ffile-prefix-map='+str(dest)+'='+str(S),'-ivfsoverlay',str(overlay)]
                dst.write_text('#!/bin/bash\nold='+shlex.quote(str(dest/'kernel'))+'\nnew='+shlex.quote(str(S/'kernel'))+
                    '\nargv=()\nfor arg in "$@"; do\n  case "$arg" in\n'
                    '    "-fsanitize-ignorelist=$old/BUILD/obj/san/kasan-blacklist-arm64")\n'
                    '      list="$old/BUILD/obj/san/p1-virtual-paths"\n'
                    '      if [[ ! -s "$list" ]]; then\n'
                    '        tmp=$(mktemp "$list.XXXXXX") || exit 1\n'
                    '        sed "s|^src:$old/|src:$new/|" "${arg#*=}" > "$tmp" && mv "$tmp" "$list" || exit 1\n'
                    '      fi\n      arg="-fsanitize-ignorelist=$list";;\n'
                    '    "$old"/BUILD/*) ;;\n    "$old"/*.c|"$old"/*.cpp|"$old"/*.cc|"$old"/*.S) arg="$new${arg#"$old"}";;\n'
                    '  esac\n  argv+=("$arg")\ndone\nexec '+shlex.join(args)+' "${argv[@]}"\n')
                dst.chmod(0o700)
            else:dst.symlink_to(tool,target_is_directory=tool.is_dir())
    wifi=wifi_input(stop)
    leaf=deps/'build/ath10k/out/ath10k.o'
    leaf.parent.mkdir(parents=True)
    shutil.copyfile(wifi,leaf)
    check(digest(leaf)==digest(wifi),'wireless input copy mismatch')
    return overlays,touched

def candidate_input(stamp):
    """An offline candidate is a build reference only, never installation evidence."""
    from snapshot import PRIVATE
    import store_candidate as candidate
    from ios_images import verified
    check(re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',stamp),'invalid candidate')
    folder=PRIVATE/'runs'/stamp
    rec=candidate.verify_payload(folder,verified('root-store'),verified('system-radio'))
    check(candidate.read(candidate.safe(folder/'candidate.json'))==rec,'changed candidate reference')
    return folder,rec

def trial_input(number):
    """Pin a diagnostic kernel to its archived carrier and successful return."""
    from snapshot import PRIVATE
    from pack_ram import unpack_xnup
    check(re.fullmatch(r'[1-9][0-9]{1,2}',number),'invalid trial')
    folder=P/'out/validated'/('ios-'+number)
    ref=json.loads((ROOT/f'evidence/p1/ios-{number}.json').read_bytes())
    check(re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',ref['run']) and ref['manual_return_verified'] and
          ref['complete_final_log'] and not ref['kernel_panic_in_received_log'] and
          ref['returned_store']['installed_slot_verified'] and ref['returned_store']['desktop'] and
          ref['installed_source']['data']=='ram' and ref['installed_source']['package']==ref['returned_store']['package'],
          'unverified diagnostic return')
    run=PRIVATE/'runs'/ref['run']
    carrier=run/'ios.xnup';kernel=folder/'kernel.macho'
    check(kernel.resolve()==kernel and carrier.resolve()==carrier and digest(kernel)==ref['kernel_sha256'] and
          unpack_xnup(carrier.read_bytes())['kernel']==kernel.read_bytes() and
          json.loads((run/'returned-store.json').read_bytes())==ref['returned_store'],'different diagnostic kernel or slot')
    return folder,ref

def run(package,label,stop,jobs,*,candidate=False,trial=False):
    check(re.fullmatch(r'[a-zA-Z0-9_-]{1,36}',label) and 1<=jobs<=12 and 1<=stop<=999,'invalid build parameters')
    check(not (candidate and trial),'select one reference type')
    if trial:
        folder,ref=trial_input(package)
    elif candidate:
        folder,ref=candidate_input(package)
    else:
        folder,meta=store_package.verify(package,full=False)
        ref=meta['record']
    env=os.environ.copy()
    env.update(version_inputs(folder/'kernel.macho'))
    env['JOBS']=str(jobs)
    dest=P/'out/rebuild'/label
    dest.parent.mkdir(mode=0o700,exist_ok=True)
    log=P/'logs'/('clean-kernel-'+label+'.log')
    check(not log.exists() and not dest.exists(),'build label in use')
    wifi=wifi_input(stop)
    inputs=digest(wifi)
    overlays, touched = tree(dest,stop)
    print('pristine source exported,',len(overlays),'patches replayed, fresh BUILD pending',flush=True)
    with log.open('xb') as f:
        subprocess.run(['bash','scripts/build-components.sh','kernel'],cwd=dest,env=env,
                       stdout=f,stderr=subprocess.STDOUT,check=True)
    san=dest/'kernel/BUILD/obj/san'
    original=(san/'kasan-blacklist-arm64').read_bytes()
    canonical=original.replace(b'src:'+os.fsencode(dest/'kernel')+b'/',b'src:'+os.fsencode(S/'kernel')+b'/')
    check(canonical!=original and (san/'p1-virtual-paths').read_bytes()==canonical,'sanitizer path substitution')
    image=dest/'build/artifacts/kernel.macho'
    check(version_inputs(image)==version_inputs(folder/'kernel.macho') and digest(wifi)==inputs,'build version or dependency drift')
    sha=digest(image)
    result=dict(package=package,base=BASE,patches=len(overlays),patch_series_sha256=hashlib.sha256(
          b''.join(bytes.fromhex(digest(p)) for p in overlays)).hexdigest(),fresh_object_directory=True,
          reused_inputs=['toolchain','SDK','ath10k.o'],wifi_sha256=inputs,matched_build_metadata=True,
          compiler_prefix_map=True,clang_vfs_overlay=True,canonical_sanitizer_paths=True,reference_sha256=ref['kernel_sha256'],rebuilt_sha256=sha,bytes=image.stat().st_size,
          device_tested=False,**compare_images(folder/'kernel.macho',image))
    if candidate:result['candidate']=result.pop('package')
    if trial:result['trial']=int(result.pop('package'))
    write_json(ROOT/f'evidence/p1/clean-kernel-{label}.json',result)
    print(json.dumps(result,indent=2))
    check(result['equal_outside_lc_uuid'],'non-UUID kernel differences found, see report')
    return result
if __name__=='__main__':
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('package');p.add_argument('label');p.add_argument('--patches',type=int,required=True)
    p.add_argument('--jobs',type=int,default=6)
    kind=p.add_mutually_exclusive_group()
    kind.add_argument('--candidate',action='store_true',help='use an offline store_candidate payload as the reference')
    kind.add_argument('--trial',action='store_true',help='use a completed RAM trial number as the reference')
    a=p.parse_args()
    run(a.package,a.label,a.patches,a.jobs,candidate=a.candidate,trial=a.trial)
