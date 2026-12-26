"""Bind the dual-edge RAM workload to the handset DT, current objects and staged files."""
import argparse,os,subprocess,stat
from snapshot import ROOT,check
from store_recovery import write_json
from ios_images import digest
from pack_ram import S,P
from board import cells,ranges
import slpi_inputs as slpi,sensor_rpc_inputs as rpc,audio_inputs as audio,tfa_inputs

def hardware(dt):
    sensors=slpi.layout(dt)
    session=rpc.board_session(dt)
    path='/reserved-memory/pil_adsp_region'
    a=dt['/soc/qcom,lpass@17300000']
    channel=dt['/soc/qcom,glink/adsp']
    smp=dt['/soc/qcom,smp2p-adsp@1799000c']
    g=dt['/soc/mailbox@17c00000'];sys=dt['/soc/syscon@17c0000c']
    check(cells(a['memory-region'])==cells(dt[path]['phandle']) and
          cells(a['qcom,pas-id'])==[1] and cells(a['qcom,smem-id'])==[423] and
          cells(a['mboxes'])==cells(dt[slpi.SSC]['mboxes']) and
          cells(channel['mboxes'])==cells(g['phandle'])+[8] and
          cells(smp['qcom,ipc'])==cells(sys['phandle'])+[0,10] and
          cells(smp['qcom,smem'])==[443,429] and
          cells(smp['qcom,remote-pid'])==cells(channel['qcom,remote-pid'])==[2],
          'unverified audio edge')
    check({sensors['glink_bit'],sensors['smp2p_bit']}.isdisjoint({0,8,10}) and
          {sensors['local_item'],sensors['crash_item'],sensors['remote_item']}.isdisjoint({443,429,423})
          and sensors['host']!=2 and sensors['pas']!=1,'colliding edge resources')
    (a0,a1),=ranges(dt[path]['reg']);(s0,s1),=ranges(dt[slpi.REGION]['reg'])
    check(a0<a1<=s0<s1 and a1-a0==0x2200000,'overlapping PIL reservations')
    route=cells(dt['/soc/qcom,msm-audio-apr/qcom,msm-audio-ion']['iommus'])
    check(route==cells(dt['/soc/apps-smmu@0x15000000']['phandle'])+[0x1b21,0] and
          route[1] not in session['streams'] and session['sid']==0x5a1 and
          0x100000000+0x10000000+0x100000<=session['iova'],'colliding DMA plan')
    return dict(audio_sid=route[1],sensor_sid=session['sid'],audio_bytes=a1-a0,sensor_bytes=s1-s0,
                exclusive_firmware_regions=True,separate_doorbells=True,separate_smem_hosts=True,shared_aop=True)

def symbols(root=S):
    folder=root/'kernel/BUILD/obj/DEVELOPMENT_ARM64_BCM2837/bsd/DEVELOPMENT'
    def nm(name,*flags):
        q=folder/(name+'.o')
        check(q.resolve()==q and q.is_file(),'missing edge object')
        return {s.split()[-1] for s in subprocess.check_output(['nm',*flags,q],text=True).splitlines() if s.strip()}
    audio='hakios.adsp';sensor='p1-sensor-edge'
    a=nm(audio);s=nm(sensor)
    common={'_dsp_lock','_glink','_dsp_started','_qrtr_peer','_link_runs','_smp2p_agreed'}
    check(common<=a&s and not common&(nm(audio,'-g')|nm(sensor,'-g')),'shared DSP state')
    exports={'_p1_sensor_configure','_p1_sensor_audio_ready','_p1_sensor_stop_edge','_sysctl__kern_p1_motion'}
    if '_p1_erm_observe' in s:
        exports.add('_p1_erm_observe')
        check('_p1_erm_observe' in nm('hakios.haptic','-u'),'no IMU consumer')
    if '_sysctl__kern_p1_light' in s:
        exports.add('_sysctl__kern_p1_light')
    check(nm(sensor,'-gU')==exports and not exports&nm(audio,'-gU') and '_apr_events' in a-s
          and {'_p1_motion','_p1_ssc'}<=s-a and
          not any(k.startswith(('_hakios_adsp_','_hakios_sound_','_hakios_mic_')) for k in nm(sensor,'-u')),
          'mixed sensor and audio owners')
    check({'_hakios_aop_mailbox_lock','_hakios_smem_alloc_lock','_p1_dsp_log_lock'}<=s&a
          and '_hakios_smmu_lock' in s&nm('hakios.sound'),'missing resource lock')
    return dict(private_state_checked=sorted(common),sensor_exports=sorted(exports),only_one_motion_sysctl=True,
        input_sha256={k:digest(folder/(k+'.o')) for k in (audio,sensor,'hakios.sound')})

def inspect():
    target=hardware(slpi.board.tree())
    check(hardware(slpi.parse((P/'out/board/raphael.dtb').read_bytes()))==target,'staged board mismatch')
    report=dict(hardware=target,objects=symbols(),kernel_sha256=digest(S/'build/artifacts/kernel.macho'),
                device_tested=False)
    revision=160 if b'P1service: streaming=' in (S/'build/artifacts/kernel.macho').read_bytes() else 159
    obj=S/'kernel/BUILD/obj/DEVELOPMENT_ARM64_BCM2837/bsd/DEVELOPMENT/p1-sensor-edge.o'
    if '_hakios_raphael_store_av' in subprocess.check_output(['nm','-u',obj],text=True):
        check(revision==160,'store service without the shutdown-driven kernel')
        revision=161
    if '_sysctl__kern_p1_light' in report['objects']['sensor_exports']:
        kernel=(S/'build/artifacts/kernel.macho').read_bytes()
        check(revision==161 and b'Raphael ambient light and proximity state' in kernel,'incomplete light snapshot')
        revision=162
        if b'P1loc: peer=' in kernel: revision=163
        if b'P1loc: standalone=' in kernel: revision=164
        if b'P1loc: epochs=' in kernel: revision=165
        if b'P1loc: searched=' in kernel: revision=166
        if b'P1erm: complete=' in kernel: revision=167
        if b'P1feel: armed=' in kernel: revision=168
        if b'P1buzz: armed=' in kernel: revision=169
        if b'P1act: ready=' in kernel: revision=170
        if b'P1loc: subscription=' in kernel: revision=171
        if b'P1loc: periodic=' in kernel: revision=172
        if b'P1loc: origin=' in kernel: revision=173
        if b'P1loc: vendor_hosts=' in kernel: revision=174
        if b'P1loc: xtra_plan=' in kernel: revision=175
        if b'P1act: store=1' in kernel: revision=176
    write_json(ROOT/f'evidence/p1/dual-dsp-inputs-{revision}.json',report)
    return report

def validate(tree,level=9):
    import passive_loc
    check(level in (9,10),'unknown paired mode')
    from store_root import U
    check(tree==U/'root-device' and tree.resolve()==tree,'not a temporary device image')
    files=audio.plan()
    tfa_inputs.verify()
    names={f.name for f in files}
    check({f.name for f in (tree/'fw').glob('adsp.*')}==names,'different ADSP components')
    for f in files:
        staged=tree/'fw'/f.name
        check(staged.resolve()==staged and digest(staged)==digest(f) and stat.S_IMODE(staged.stat().st_mode)==0o644,
              'unverified ADSP component')
    light=os.path.lexists(tree/'bin/p1-light')
    if light:
        import light_inputs
        check(level==10,'light needs a live sensor service')
        light_inputs.validate(tree)
    player=tree/'bin/av-playback'
    check(player.resolve()==player and stat.S_IMODE(player.stat().st_mode)==0o755 and
          digest(player)==digest(P/'out/probes/motion/av-playback') and ('p1_slpi=%d\0'%level).encode() in player.read_bytes() and
          (tree/'etc/rc.jobs').read_bytes()==(passive_loc.light_jobs(tree) if light else (ROOT/'p1/src/rc-dual-dsp').read_bytes()),'different playback fixture')

if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--inspect',action='store_true',required=True)
    ap.parse_args()
    print(inspect())
