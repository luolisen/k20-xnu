"""Cross-check the one-shot Raphael ABL request against the live and packaged DT."""
import argparse,hashlib,json,subprocess,os,re,time,fcntl
from pathlib import Path
from snapshot import ROOT,PRIVATE,check
from board import parse,cells
from pack_ram import M,P,S
from ios_images import digest
import ram,rtc
REFERENCE='drivers/power/reset/msm-poweroff.c'
FILES={'drivers/input/misc/qpnp-power-on.c':'8226cbe7bfb803ecd58b63329d6b0e872b61dbc25b76cf8f886e81e127d7a718',
       'include/linux/input/qpnp-power-on.h':'eacd908fd173b89655b84e43863a446c224b8ea2c830b5c321107db229933b58'}
SOURCE_SHA='c18807e2c49c5a49ce0f73e35a7bf6e678484c36a4100f3e15f405bac4e339c4'
def verify():
    raw=P/'src/board-ref/msm-poweroff.c'
    url='https://raw.githubusercontent.com/MiCode/Xiaomi_Kernel_OpenSource/'+rtc.REV+'/'+REFERENCE
    if not raw.exists():
        body=subprocess.check_output(['curl','-fsSL','--max-time','60',url])
        check(hashlib.sha256(body).hexdigest()==SOURCE_SHA,'restart reference changed')
        raw.parent.mkdir(parents=True,exist_ok=True)
        with raw.open('xb') as out:out.write(body)
    check(raw.resolve()==raw and digest(raw)==SOURCE_SHA,'unexpected kernel reference')
    rtc.reference()
    for name,want in FILES.items():
        file=raw.parent/Path(name).name
        if not file.exists():
            b=subprocess.check_output(['curl','-fsSL','--max-time','60',url.replace(REFERENCE,name)])
            check(hashlib.sha256(b).hexdigest()==want,'unknown reset input')
            with file.open('xb') as fp:fp.write(b)
        check(file.resolve()==file and digest(file)==want,'changed PON reference')
    pon=(raw.parent/'qpnp-power-on.c').read_text()
    header=(raw.parent/'qpnp-power-on.h').read_text()
    check('GENMASK(7, 1), (reason << 1)' in pon and '((pon)->base + 0x8F)' in pon and
          re.search(r'PON_GEN2_PRIMARY\s+0x04',pon) and re.search(r'PON_RESTART_REASON_BOOTLOADER\s*= 0x02',header) and
          'qpnp_pon_check_hard_reset_stored()' in raw.read_text(),'incompatible PON source')
    src=raw.read_text()
    section=src.split('if (!strncmp(cmd, "bootloader", 10)) {',1)[1].split('}',1)[0]
    check('PON_RESTART_REASON_BOOTLOADER' in section and '__raw_writel(0x77665500, restart_reason);' in section and
          '"qcom,msm-imem-restart_reason"' in src and 'restart_reason = of_iomap(np, 0)' in src,'unrecognized bootloader request')
    board=M/'Platforms/Xiaomi/raphaelPkg/Library'
    conf=(board/'ConfigurationMapLib/ConfigurationMapLib.c').read_text()
    mapping=(board/'MemoryMapLib/MemoryMapLib.c').read_text()
    check('{"SharedIMEMBaseAddr", 0x146BF000}' in conf and
          '{"IMEM Base", 0x14680000, 0x00040000, NoHob, MMAP_IO, INITIALIZED, Conv, NS_DEVICE}' in mapping,'unexpected memory map')
    live=ram.PRE/'live.dtb'
    check(digest(live)==json.loads((ram.PRE/'snapshot.json').read_text())['files']['live.dtb']['sha256'],'live DT changed')
    for blob in (live,P/'out/board/raphael.dtb'):
        tree=parse(blob.read_bytes())
        path,=[k for k,v in tree.items() if v.get('compatible')==b'qcom,msm-imem-restart_reason\0']
        node=tree[path];parent=tree[path.rsplit('/',1)[0]]
        check(cells(parent['reg'])==[0x146BF000,4096] and cells(parent['ranges'])==[0,0x146BF000,4096] and
              cells(node['reg'])==[0x65c,4] and node.get('status',b'okay\0') in (b'okay\0',b'ok\0'),'IMEM restart DT mismatch')
        pon_path,=[k for k,v in tree.items() if 'qcom,store-hard-reset-reason' in v]
        node=tree[pon_path]
        check(pon_path==rtc.PM+'/qcom,power-on@800' and 'qcom,system-reset' in node and
              node['compatible']==b'qcom,qpnp-power-on\0' and cells(node['reg'])==[0x800,0x100] and
              cells(tree[rtc.DT]['reg'])[2:4]==[0xc600000,0x2000000] and cells(tree[rtc.DT]['qcom,ee'])==[0],'PON DT')
    c=(S/'xnuloader/p1-pon.inc').read_text()
    check('P1_PON_BOOTLOADER 2U' in c and 'P1_PON_SCRATCH 0x8fU' in c and 'P1_PON_GEN2_PRIMARY 4U' in c and
          'P1_PON_WRITER 0x0c600000ULL' in c and '{"PMIC ARB SPMI", 0x0C400000, 0x02800000' in mapping,'PON loader or mapping')
    desc=dict(reference=url,sha256=SOURCE_SHA,pon_reference=FILES,live_and_packed_dtb_match=True,mu_device_mapping=True,
              gen2_primary_required=True,hard_reset_reason=True,reason_mask=254,bootloader_reason=2,
              touched_pmic_registers_if_requested=['PM8150 PON SOFT_RB_SPARE'],imem_write=False,uses_misc=False)
    (ROOT/'evidence/p1/restart-route.json').write_text(json.dumps(desc,indent=2)+'\n')
    return desc
def request(serial):
    verify()
    check(serial=='xnuloader' and ram.devices()==[serial] and ram.var(serial,'product')==serial,'unexpected loader')
    res=ram.var(serial,'result')
    check(res.startswith(('not-started','returned','idle','none')),'loader is not idle')
    state=ram.var(serial,'p1-restart')
    check(re.fullmatch(r'pon2-(?:0[0145]|4[01])',state),'PON restart slot busy or unknown, no reset')
    ram.log('idle loader, PON scratch state',state)
    check('OKAY' in ram.fb(serial,'oem','p1-fastboot',timeout=12),'request rejected')
    time.sleep(1)
    target=ram.wait_type('raphael',80)
    check(ram.from_phone(target),'stock bootloader mismatch')
    return target
def trial():
    verify()
    import rescue,gpt
    from datetime import datetime,timezone
    lock=(PRIVATE/'ram.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    rescue.android_guard()
    check(len(gpt.capture())==6,'initial GPT')
    run=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    d=PRIVATE/'runs'/run;d.mkdir(mode=0o700)
    serial=ram.enter('DEBUG')
    ram.ready(serial,d)
    result=ram.var(serial,'result');state=ram.var(serial,'p1-restart')
    ram.log('diagnostic idle status',result[:46],'PON',state)
    check(result.startswith(('not-started','idle','none')),'unexpected loader state')
    good=False
    try:
        request(serial);good=True
        ram.log('stock bootloader observed after PON request')
    finally:
        seen=ram.devices()
        if seen==['xnuloader']:
            check(ram.var(serial,'result').startswith(('not-started','idle','none')),'active kernel')
        ram.back()
        rescue.android_guard()
        check(len(gpt.capture())==6,'return GPT')
        doc=dict(run=run,initial_reason=state,stock_fastboot_observed=good,android_and_su_returned=True,
                 verified_gpt_luns=6,boot_and_recovery_unchanged=True,loader_sha256=digest(S/'build/artifacts/loader.efi'))
        (ROOT/f'evidence/p1/restart-test-{run}.json').write_text(json.dumps(doc,indent=2)+'\n')
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--trial',action='store_true')
    if ap.parse_args().trial:trial()
    else:print(verify())
