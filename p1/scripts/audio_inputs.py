"""Match this phone's ADSP MDT and amplifier/pin definitions before staging."""
import json,re,shutil,struct,sys
from pathlib import Path
from board import parse,cells,ranges,P
from snapshot import check,PRIVATE,ROOT
from ios_images import digest
from pack_ram import S

def plan():
    pre=PRIVATE/'pre-p1';dtb=pre/'live.dtb'
    check(digest(dtb)==json.loads((pre/'snapshot.json').read_text())['files'][dtb.name]['sha256'],'live device tree')
    dt=parse(dtb.read_bytes())
    bus='/soc/i2c@884000';amp=dt[bus+'/tfa98xx@34']
    check(amp['compatible']==b'nxp,tfa98xx\0' and amp['status'].rstrip(b'\0') in (b'ok',b'okay') and
        tuple(cells(amp["reg"]))==(0x34,) and cells(amp['reset-gpio'])[1]==59,'unexpected codec')
    handle=cells(dt[bus]['pinctrl-0'])[0]
    pin,=[k for k,v in dt.items() if v.get('phandle')==struct.pack('>I',handle)]
    check(dt[pin+'/mux']['pins']==b'gpio114\0gpio115\0' and dt[pin+'/mux']['function']==b'qup1\0','amplifier bus')
    mux={v for rec in dt.values() if rec.get('function')==b'qua_mi2s\0' for v in rec.get('pins',b'').split(b'\0')}
    check(mux.issuperset({b'gpio137',b'gpio138',b'gpio139'}),'MI2S group')
    import board_refs as refs
    ion=dt['/soc/qcom,msm-audio-apr/qcom,msm-audio-ion']
    handle,sid,flags=cells(ion['iommus'])
    smmu=dt['/soc/apps-smmu@0x15000000']
    check(cells(smmu['phandle'])==[handle] and cells(smmu['reg'])[:2]==[0x15000000,0x100000] and
          'qcom,smmu-enabled' in ion and cells(ion['qcom,smmu-version'])==[2] and (sid,flags)==(0x1b21,0) and
          cells(ion['qcom,smmu-sid-mask'])==[0,15] and 'qcom,iova-start-addr' not in ion,'audio stream mapping')
    src=refs.source('audio-kernel/dsp/msm_audio_ion.c').read_text()
    check('#define MSM_AUDIO_ION_VA_START 0x10000000' in src and '#define MSM_AUDIO_SMMU_SID_OFFSET 32' in src and
          'smmu_sid = (iommuspec.args[0] & smmu_sid_mask)' in src and 'smmu_sid << MSM_AUDIO_SMMU_SID_OFFSET' in src and
          'iova_start_addr = MSM_AUDIO_ION_VA_START' in src,'audio DMA source mismatch')
    snd=(S/'kernel/bsd/dev/hakios.sound.c').read_text()
    check('hakios_is_raphael() ? 0x1b21 : 0x1801' in snd and
          re.search(r'#define AUDIO_ADDRESSES\s+0x10000000ull',snd) and
          re.search(r'#define AUDIO_STREAM_BITS\s+\(1ull << 32\)',snd),'audio stream mismatch')
    [(lo,hi)]=ranges(dt['/reserved-memory/pil_adsp_region']['reg'])
    c=(S/'kernel/bsd/dev/hakios.adsp.c').read_text()
    check(f'hakios_is_raphael() ? 0x{lo:08x}u' in c and f'hakios_is_raphael() ? 0x{hi-lo:08x}u' in c and
          'data && disk==1' in c,'kernel ADSP reservation or disk')
    vendor=P/'private/vendor';manifest=json.loads((vendor/'manifest.json').read_text())
    def source(name):
        path=vendor/'audio'/name;row=manifest['audio/'+name]
        check(path.resolve()==path and path.is_file() and row['size']==path.stat().st_size and digest(path)==row['sha256'] and
              row['source']=='/vendor/firmware_mnt/image/'+name,'audio input '+name)
        return path
    files=[source('adsp.mdt')];m=files[0].read_bytes()
    check(m[:6]==b'\x7fELF\1\1' and struct.unpack_from('<I',m,28)[0]==52,'MDT type')
    stride,n=struct.unpack_from('<HH',m,42)
    check(stride==32 and 3<=n<=64 and 52+32*n<=len(m)<=16384,'MDT layout')
    spans=[];h=[]
    for i in range(n):
        typ,off,va,pa,size,mem,flag,alignment=struct.unpack_from('<8I',m,52+i*32)
        if flag>>24&7==2:h.append(size);continue
        if typ!=1 or not mem:continue
        check(lo<=pa<pa+mem<=hi and size<=mem and all(pa>=b or pa+mem<=a for a,b in spans),'ADSP segment bounds')
        spans.append((pa,pa+mem))
        if size:
            name=source('adsp.b%02d'%i)
            check(name.stat().st_size==size,'ADSP length');files.append(name)
    check(min(a for a,b in spans)==lo and h==[len(m)-52-32*n],'MDT hash table')
    report=dict(adsp_dt_reservation_bytes=hi-lo,adsp_segments=len(spans),files=len(files),bytes=sum(p.stat().st_size for p in files),
                file_digests_verified=True,codec_dt='nxp,tfa98xx',i2c_pins=[114,115],reset_pin=59,mi2s_pins=[137,138,139],
                md=1,codec_hardware_id_verified=False,audio_stream=hex(sid),smmu_dt_and_driver_verified=True)
    (ROOT/'evidence/p1/audio-inputs.json').write_text(json.dumps(report,indent=2)+'\n')
    print('verified audio sources',report)
    return files

def stage(tree):
    fw=Path(tree).resolve()/'fw'
    check(fw.parent.name in ('root-audio','root-store','root-field','root-device','root-camfront') and fw.parent.parent==Path('/Volumes/K20P1Build/build/userland')
          and fw.is_dir() and fw.resolve()==fw,'unexpected audio staging area')
    for p in plan():
        dst=fw/p.name;check(not dst.exists() and not dst.is_symlink(),'unexpected firmware path')
        shutil.copyfile(p,dst);dst.chmod(0o644);check(digest(p)==digest(dst),'audio copy')
if __name__=='__main__':
    if len(sys.argv)==1:plan()
    else:stage(sys.argv[1])
