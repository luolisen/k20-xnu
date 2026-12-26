#!/usr/bin/env python3
"""Export only named numerical fields from the local USB logs. Never copy raw console lines."""
import argparse,hashlib,json,math,re,struct,statistics
from pathlib import Path
from snapshot import PRIVATE,ROOT,check
from pack_ram import unpack_xnup,P,sha

def stats(times):
    gaps=[b-a for a,b in zip(times,times[1:]) if b>a]
    if not gaps:return {'steps':0}
    sorted_gaps=sorted(gaps)
    return dict(steps=len(gaps),fps=round(len(gaps)*1e6/sum(gaps),2),median_ms=round(statistics.median(gaps)/1000,2),
                p95_ms=round(sorted_gaps[math.ceil(len(gaps)*.95)-1]/1000,2),
                over_18_ms=sum(d>18000 for d in gaps),over_34_5_ms=sum(d>34500 for d in gaps),over_100_ms=sum(d>=100000 for d in gaps))
def gestures(t):
    # Positions must match the scripted coordinates exactly. Restrict the window to the
    # commanded movement and brief deceleration. Keep long gaps visible in the statistics.
    starts=sorted({(int(us),int(x),int(y)) for x,y,us in re.findall(r'tl: p 1 0 (\d+) (\d+) at (\d+)\b',t)})
    done=sorted({int(ts) for ts in re.findall(r'tl: v \d+ ready \d+ shown \d+ done (\d+)\b',t)})
    commits=sorted({tuple(map(int,m)) for m in re.findall(r'tl: a (\d+) (\d+) (\d+)\b',t)})
    inputs={int(a):int(b) for a,b in re.findall(r'tl: i 1 posted (\d+) read \d+ sent (\d+)\b',t)}
    swaps=sorted({tuple(map(int,m)) for m in re.findall(r'tl: v \d+ ready (\d+) shown \d+ done (\d+)\b',t)})
    seq=[(32768,65207,290,'home'),(57671,33423,330,'next'),(58326,33423,700,'library-drag'),(58326,33423,320,'library-swipe'),(7864,33423,340,'right-1'),(7864,33423,340,'right-2')]
    events=[];after=0
    for x,y,duration,name in seq:
        when=next((ts for ts,a,b in starts if (x,y)==(a,b) and ts>after),None)
        if when is None:break
        after=when
        end=when+(duration+250)*1000
        frames=[ts for ts in done if when<=ts<end]
        row=dict(gesture=name,window_ms=duration+250,other_touch_downs=sum(when<ts<end for ts,_,_ in starts),**stats(frames))
        # A refresh might have been in flight before the input arrived. Only
        # consider swaps whose producer first became ready after this event.
        first=next(((r,d) for r,d in swaps if when<=r<=d<end),None)
        if first:
            row.update(first_new_ready_ms=round((first[0]-when)/1000,3),first_new_present_ms=round((first[1]-when)/1000,3))
        if when in inputs:row['input_dispatch_ms']=round((inputs[when]-when)/1000,3)
        phases=[(a,b,c) for a,b,c in commits if when<=a<=b<=c<end]
        if phases:
            row['longest_springboard_precommit_ms']=round(max(b-a for a,b,c in phases)/1000,3)
            row['longest_springboard_commit_ms']=round(max(c-b for a,b,c in phases)/1000,3)
        events.append(row)
    return events
def extract(n,device_run=None):
    check(re.fullmatch(r'[0-9]{2,3}',n),'run number')
    host=(P/f'logs/phone-ios-{n}.log').read_text(errors='replace')
    if device_run:
        check(re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',device_run) and
              not re.search(r'run \d{8}T\d{6}Z ios |RAM boot ',host),'use the original host trace')
        stamp=device_run
    else:stamp=re.search(r'run (\d{8}T\d{6}Z) ios (DEBUG|RELEASE)',host)[1]
    d=PRIVATE/'runs'/stamp
    txt='\n'.join(f.read_bytes().decode('utf8','replace').replace('\r','') for f in sorted(d.glob('*.log')))
    data=unpack_xnup((d/'ios.xnup').read_bytes())
    facts={'run':stamp,'kernel_sha256':sha(data['kernel']),'root_sha256':sha(data['ramdisk']),
           'boot_sha256':None if device_run else re.search(r'RAM boot ([a-f0-9]{64})',host)[1],
           'springboard_finished':'System shell "com.apple.springboard" finished startup' in txt,
           'coreanimation_fd640':bool(re.search(r'OpenGL ES 3 context for CoreAnimation[^\n]*; FD640;',txt)),
           'gt9886_ready':'raphael-touch: GT9886 ready' in txt,
           'kernel_panic_in_received_log':'panic(cpu' in txt,
           'scheduled_return':'loader_return_after expired' in txt and 'loader result returned' in host,
           'host_timeouts':host.count('transient USB query fastboot timeout'),
           'rejected_snapshots':host.count('scanout changed during snapshot'),
           'screens_received':len(list(d.glob('screen-*.png'))),
           'android_automatic_return':'Android boot completed, same phone, ADB root OK' in host,
           'complete_final_log':(d/'kernel.log').is_file(),
           'gestures':gestures(txt)}
    if (d/'results.json').is_file():
        outcome=json.loads((d/'results.json').read_text())['result'].split()[0]
        check(outcome in ('returned','not-started','hung','no-such-core','idle'),'unexpected loader result')
        facts['loader_outcome']=outcome
        facts['heartbeat_lost']='THE KERNEL HUNG on core ' in txt
        facts['manual_return_verified']=bool(outcome=='returned' and (d/'interactive-returned').is_file()
                and 'the host asked for the end of the run' in txt and not facts['kernel_panic_in_received_log'])
        if (d/'cold-after-hang.json').is_file():
            emergency=json.loads((d/'cold-after-hang.json').read_text())
            check(outcome=='hung' and facts['heartbeat_lost'] and not emergency['orderly'] and
                  emergency['log_sha256']==sha((d/'kernel.log').read_bytes())==sha((d/'hung-readback.log').read_bytes()),
                  'wrong RAM hang recovery record')
            facts['cold_reset_after_hang']=True
    gpt=P/f'logs/gpt-after-ios{n}.log'
    if (d/'from-store.json').is_file():
        import store_dev,store_manage as mg
        origin=mg.load(d/'from-store.json')
        returned=mg.load(d/'returned-store.json')
        check(returned['package']==origin['package'] and returned['installed_slot_verified'] and
              returned['desktop'],'missing return to installed iOS')
        store_dev.check_profile(d,data['cmdline'].rstrip(b'\0').decode('ascii'))
        check(data['p1map']==(d/'local.map').read_bytes() and 'p1lab' not in data and
              'P1 UFS: system verified bytes=%d extents=1 crc=%x '%(origin['system_bytes'],origin['crc']) in txt and
              'P1 store: dedicated HFSX mailbox' not in txt,'temporary System mapping did not match')
        facts['installed_source']=origin
        facts['returned_store']=returned
        if (d/'cold-after-stall.json').is_file():
            import loc_recover
            facts.update(loc_recover.audit(n,d,data,origin))
    if gpt.exists():
        verified=json.loads(gpt.read_text().splitlines()[-1])
        facts['post_run_gpt_ok']=len(verified)==6 and all(e['matches_p0'] and e['both_crcs_ok'] for e in verified)
    for key,keys,rx in [
      ('store_io','reads writes bytes flushes errors checked physical',r'P1 store: reads=(\d+) writes=(\d+) bytes=(\d+) flushes=(\d+) errors=(\d+) checked=(\d+) physical=(\d+)'),
      ('store_response','generation sectors pages',r'HFSX readback PASS generation (\d+) logical sectors (\d+) pages (\d+)'),
      ('lab_bus','reads writes bytes flushes errors flash_writes',r'P1 bus: reads=(\d+) writes=(\d+) bytes=(\d+) flushes=(\d+) errors=(\d+) flash-writes=(\d+)'),
      ('sb_warm','before after lookup_us load_us layout_us',r'p1warm: before=(\d+) after=(\d+) lookup=(\d+) load=(\d+) layout=(\d+) us'),
      ('lab_load','bytes extents',r'P1 lab: validated read-only HFSX input, md2 bytes=(\d+) extents=(\d+)'),
      ('lab_fs','md block blocks free journal',r'K20/P1 data fs=hfs md=(\d+) block=(\d+) blocks=(\d+) free=(\d+) journal=(\d+)'),
      ('lab_test','var previous next bytes fsync remount',r'K20/P1 data PASS var=(\d+) previous=(\d+) next=(\d+) bytes=(\d+) fsync=(\d+) remount=(\d+)'),
      ('sim','mode state slot nas_answers',r'raphael-sim: summary mode=(-?\d+) state=(\d+) slot=(\d+) primary=(?:0x)?[a-f0-9]+ NAS-answers=(\d+)'),
      ('cell','sim slot mode up registered data rat ipa stage resources',r'K20/P1 cell sim=(-?\d+) slot=(-?\d+) mode=(-?\d+) up=(-?\d+) registered=(-?\d+) data=(-?\d+) rat=(-?\d+) ipa=(-?\d+) stage=(-?\d+) resources=(-?\d+)'),
      ('front_dma','frames changed zeros varied_rows written_rows retry off paths smmu bridges published',r'raphael-front: real RAW DMA (?:CANDIDATE|FAILED) WMdone=\S+ top=\S+ completed=(\d+) changed=(\d+) zeros=(\d+) varied-rows=(\d+) written-rows=(\d+) content-retry=(\d+) sensor-off=(\d+) paths=(\d+) SMMU=(\d+) bridges=(\d+); export frames=(\d+)'),
      ('wifi_gate','passive ready en0 power channels elapsed_ms channel_error power_error',r'K20/P1 WLAN gate passive=(\d+) ready=(\d+) en0=(\d+) power=(\d+) channels=(\d+) elapsed_ms=(\d+) rc=(\d+) prc=(\d+)'),
      ('wifi_scan','status passive bss',r'K20/P1 WLAN scan status=(-?\d+) passive=(\d+) bss=(\d+)'),
      ('wifi_scan_results','count ghz24 ghz5 invalid terminal_errno',r'K20/P1 WLAN results=(\d+) low=(\d+) high=(\d+) invalid=(\d+) end=(\d+)'),
      ('wifi_rmtfs_ram_sectors','read written',r'RMTFS RAM-only sectors read (\d+), written (\d+); no block writes'),
      ('wifi_ioctl_get','type requested answered',r'apple80211: in this run: get (\d+) \([A-Z_?0-9]+\) (\d+) times, answered (\d+) times'),
      ('focus_motion','session target actual success effective_frame',r'raphael-af: session=(\d+) move target=(\d+) actual=(\d+) success=(\d+) effective-frame=(\d+)'),
      ('focus_frames','target actual frames',r'K20/P1 focus target=(\d+) actual=(\d+) frames=(\d+)'),
      ('front_config','ok stopped',r'raphael-front: sensor configuration=(\d+) stopped=(\d+)'),
      ('front_capture','ok off clean',r'raphael-front: bounded shot=(\d+) sensor-off=(\d+) receiver-clean=(\d+)'),
      ('av_controls','af caf point min_zoom max_zoom format_max',r'K20/P1 AV af=(\d+) caf=(\d+) point=(\d+) min=([\d.]+) max=([\d.]+) format=([\d.]+)'),
      ('av_zoom','target actual',r'K20/P1 AV zoom target=([\d.]+) actual=([\d.]+)'),
      ('av_zoom_result','rc restored',r'K20/P1 AV zoom rc=(\d+) restored=(\d+)'),
      ('bt_reset_quiet','intervals busy',r'raphael-bt: P1 reset quiet intervals=(\d+) busy=(\d+)'),
      ('bt_uart','physical virtual',r'raphael-bt: step 9: physical UART (\d+); virtual H4 termios (\d+)'),
      ('front_shot','ok motor_requested motor_ready raised',r'raphael-front: shot-test=(\d+) motor-requested=(\d+) motor-ready=(\d+) raised-sequence=(\d+)'),
      ('radio','tick bt en0 up running ipv4 bytes errors writes soc c',r'K20/P1 radio tick=(\d+) bt=(-?\d+) en0=(\d+) up=(\d+) running=(\d+) ipv4=(\d+) bytes=(-?\d+) ioerr=(-?\d+) writes=(-?\d+) soc=(-?\d+) c=(-?\d+)'),
      ('camera_sessions','id ok stopped cleanup completed delivered elapsed_ms',r'raphael-camera: session=(\d+) end ok=(\d+) stopped=(\d+) cleanup=(\d+) completed=(\d+) delivered=(\d+) elapsed=(\d+) ms'),
      ('actuator_id','mode transfer match',r'raphael-af: identify mode=(\d) transfer=(\d+) id=f9 match=(\d)'),
      ('actuator_move','initialized target actual success',r'raphael-af: fixed begin id=f9 init=(\d) target=(\d+) actual=(\d+) success=(\d)'),
      ('actuator_park','parked restored dac',r'raphael-af: end parked=(\d) power/pin-restore=(\d) last-dac=(\d+)'),
      ('touch','reports downs ups peak errors',r'raphael-touch: reports=(\d+) downs=(\d+) ups=(\d+) peak=(\d+) errors=(\d+)'),
      ('gl','frames errors',r'hakios-gl: after (\d+) frames:[^\n]*; (\d+) errors'),
      ('bt','stage requested',r'raphael-bt: done \(reached step (\d+) of (\d+)\)'),
      ('battery','percent mv ma c',r'battery_test: the kernel says (\d+)%, (\d+) mV, (-?\d+) mA, (\d+) C'),
      ('charge_observer','valid cable path phase limits status soc c',r'p1charge: valid=(\d+) cable=(\d+) path=(\d+) phase=(\d+) limits=(\d+) status=(\d+) soc=(\d+) T=(-?\d+)'),
      ('av_session','category active speaker volume_milli error',r'K20/P1 playback category=(\d+) active=(\d+) speaker=(\d+) volume_milli=(\d+) err=(-?\d+)'),
      ('av_playback','prepared started duration_ms progressed_ms advances error',r'K20/P1 playback prepared=(\d+) started=(\d+) duration_ms=(\d+) progressed_ms=(\d+) advances=(\d+) err=(-?\d+)'),
      ('av_closed','closed rc',r'K20/P1 playback closed=(\d+) rc=(\d+)'),
      ('panel','target rc cached backend measured feedback status bt',r'K20/P1 panel target=(-?\d+) rc=(-?\d+) cached=(-?\d+) backend=(-?\d+) panel=(-?\d+) feedback=(-?\d+) status=(-?\d+) bt=(-?\d+)'),
      ('rear','frames retries ms fps close',r'K20/P1 rear frames=(\d+) retries=(\d+) ms=([0-9.]+) fps=([0-9.]+) close=(-?\d+)')]:
        found=[tuple(float(x) if '.' in x else int(x) for x in values) for values in re.findall(rx,txt)]
        if found:
            rows=[dict(zip(keys.split(),v)) for v in dict.fromkeys(found)]
            facts[key]=max(rows,key=lambda v:v[keys.split()[0]]) if key in ('gl','touch') else rows
    facts['rear_id_0586_match']=bool(re.search(r'IMX586 real ID result=0 bytes=0586 attempts=\d+ MATCH',txt))
    facts['rear_restore_verified']='rear ID probe MATCHED; restore verified' in txt
    facts['front_id_3142_match']=bool(re.search(r'S5K3T2 real ID result=0 bytes=3142 attempts=\d+ MATCH',txt))
    facts['front_restore_verified']='front ID probe MATCHED; restore verified' in txt
    facts['front_mode_verified']='S5K3T2 OEM mode1 verified 2592x1940 DPHY4; stream off' in txt
    facts['bt_rom_21']='step 6: firmware names crbtfw21.tlv / crnv21.bin' in txt
    facts['bt_transport_ready']='raphael-bt: step 9 done:' in txt
    facts['bt_hci_init_failure_seen']='HCI initialization failed' in txt
    facts['bt_error_reporting_628']='WriteDefaultErroneousDataReporting (status=628)' in txt
    facts['bt_compat_table']=b'bvs=1' in data['cmdline'].rstrip(b'\0').split()
    facts['bt_0c5b_compat_answer']='vsc: opcode 0x0c5b answered' in txt
    facts['bt_power_state_on']='PowerState:1 managerState:5' in txt
    facts['bt_le_address_accepted']='legacy LE: real Set Random Address succeeded' in txt
    facts['bt_le_scan_enable']=bool(re.search(r'h4 > kctl cmd 0x200c len 2: 01 0c 20 02 01 ',txt) and 'for 0x200c status 0' in txt)
    facts['bt_le_scan_parameters']='for 0x200b status 0' in txt
    facts['bt_le_advertising_report_seen']=bool(re.search(r'raphael-bt: h4 < evt 0x3e len \d+: 04 3e [0-9a-f]{2} 02 0[1-9]',txt))
    facts['wifi_rmtfs_private']='RMTFS four private UFS snapshots in RAM' in txt
    facts['wifi_driver_up']='wifi: THE RADIO IS UP,' in txt
    facts['wifi_configd_service']='configd has a network service for en0' in txt
    facts['wifi_dsp_orderly_stop']='the radio is off: its DSP stopped when asked, and TrustZone has shut it down' in txt
    facts['wifi_passive_accepted']='K20/P1 WLAN passive request rc=0' in txt
    facts['wifi_wifid_scan_request']=bool(re.search(r'K20/P1 WLAN ioctl wifid=1 set=1 type=10 error=0\b',txt))
    facts['bt_address_timeout']='no Command Complete for Read_BD_ADDR' in txt
    facts['wifi_fail_steps']=sorted(set(map(int,re.findall(r'THE RADIO DID NOT COME UP: step (\d+) failed',txt))))
    stopped=re.search(r'raphael-touch: poller stopped=([01]) before CPU shutdown',txt)
    facts['touch_poll_stopped']=(stopped[1]=='1') if stopped else None
    facts['touch_fifo_not_idle']='raphael-touch: FIFO not idle on return' in txt
    facts['interrupt_console_panic']='Console I/O from interrupt-disabled context' in txt
    facts['five_finger_exit']='5 fingers held on the screen for 1500 ms: back to the loader' in txt
    gesture=re.search(r'hakios-touch: five-finger debug exit=([01])',txt)
    facts['gesture_exit_disabled']=(gesture[1]=='0') if gesture else None
    facts['manual_return_seen']='the host asked for the end of the run' in txt and 'loader result returned' in host
    if 'p1lab' in data:
        packed=re.search(r'HFSX readback PASS generation (\d+) logical sectors (\d+) pages (\d+)',host)
        if packed:facts['store_response']=dict(zip(('generation','sectors','pages'),map(int,packed.groups())))
        facts['lab_mounted_var']=b'var_hfs=md2'  in data['cmdline'].split() or b'var_hfs=md2' in data['cmdline'].rstrip(b'\0').split()
        facts['lab_bus_mounted']='init: /private/var on /dev/ufs_darwin_data' in txt
        facts['lab_mounted_var'] |= facts['lab_bus_mounted']
        facts['lab_orderly_stop']='loader: persistent stop requests orderly XNU shutdown' in txt
        facts['manual_return_seen'] |= facts['lab_orderly_stop'] and 'requested manual kernel return' in host and 'loader result returned' in host
        facts['lab_returned_clean']='P1 lab: returned HFSX bytes=536870912 crc=' in txt
        facts['lab_test_failure']='K20/P1 data failure' in txt
        facts['lab_received_fsck_ok']='HFSX readback PASS generation' in host and (d/'lab-received').is_file()
    facts['embedded_boot']=('P1 auto: embedded kernel and root' in txt and 'confirmed automatic kernel start' in host
                            and 'stage ios.xnup' not in host and 'kernel start requested' not in host)
    rec=d/'library.rwrec'
    if rec.is_file():
        b=rec.read_bytes()
        magic,w,h,num,oldest,begin=struct.unpack_from('<8sIIIIQ',b)
        stride=8+w*h*3
        check(magic==b'RWREC003' and 0<num and oldest<num and w and h and len(b)==32+num*stride,'capture size mismatch')
        stamps=[struct.unpack_from('<Q',b,32+((i+oldest)%num)*stride)[0] for i in range(num)]
        check(all(a<b for a,b in zip(stamps,stamps[1:])),'unordered frame timestamps')
        facts['recording']=dict(width=w,height=h,frames=num,bytes=len(b),duration_ms=round((stamps[-1]-stamps[0])/1e6,3))
    if b'p1rtc=' in data['cmdline']:
        import datetime
        samples=[]
        for file in sorted(d.glob('live-*.log')):
            times=re.findall(rb'(?m)^20[0-9]{2}-[01][0-9]-[0-3][0-9] [0-2][0-9]:[0-5][0-9]:[0-5][0-9]\.[0-9]{6}\+0000',file.read_bytes())
            if times:
                utc=datetime.datetime.strptime(max(times).decode(),'%Y-%m-%d %H:%M:%S.%f%z')
                samples.append(round(file.stat().st_mtime-utc.timestamp(),3))
        # Includes USB transfer, timestamp quantization and idle periods. Not a measured RTC drift.
        cmd=data['cmdline'].rstrip(b'\0').split()
        facts['rtc']=dict(host_epoch_arg=any(v.startswith(b'epoch=') for v in cmd),
                          pm8150_boot=bool(re.search(r'P1 clock: PM8150 calibrated UTC=\d+',txt)),
                          received_timed_logs=len(samples),
                          min_capture_minus_latest_device_log_s=min(samples) if samples else None,
                          samples_within_3s=sum(abs(d)<=3 for d in samples))
    cmd=data['cmdline'].rstrip(b'\0').split()
    ipa=next((int(x.split(b'=')[1]) for x in cmd if x.startswith(b'ipa_preboot=')),0)
    if ipa>=4:
        loaded=re.search(r'p1ipa: PAS authenticated mode=(\d+) verified=(\d+) segments=(\d+) resources=(\d+)',txt)
        stopped=re.search(r'p1ipa: PAS stopped=1 streams detached=([01]) context retired=([01]) vote cleanup=([01])',txt)
        streams=re.search(r'p1ipa: SMMU active streams=(\d+) tables=(\d+)',txt)
        layout=re.search(r'p1ipa: version=(\w+) shared=(\d+) restricted=(\d+)',txt)
        ready=re.search(r'p1ipa: shared=(\d+) restricted=(\d+) GSI=(\w+)',txt)
        abort=re.search(r'p1ipa: failed stage=(-?\d+) stopped=([01])',txt)
        facts['ipa']=dict(requested=ipa,pas_authenticated=bool(loaded and int(loaded[1])==ipa),
            staged_bytes=int(loaded[2]) if loaded else None,segments=int(loaded[3]) if loaded else None,
            resources=int(loaded[4]) if loaded else None,
            failed_stages=sorted(set(map(int,re.findall(r'p1ipa: failed stage=(-?\d+)',txt)))),
            streams=int(streams[1]) if streams else None,translation_tables=int(streams[2]) if streams else None,
            ipa_version=layout[1] if layout else None,shared_bytes=int(layout[2]) if layout else None,
            restricted_bytes=int(layout[3]) if layout else None,gsi_status=ready[3] if ready else None,
            readback_mismatch='p1ipa: SMMU readback mismatch' in txt,
            mismatch_registers=sorted(set(re.findall(r'p1ipa: SMMU readback mismatch at (0x[0-9a-f]+)',txt))),
            pas_stopped=bool(stopped or (loaded and abort and abort[2]=='1')),
            abort_cleanup=abort[2]=='1' if abort else None,
            streams_detached=stopped[1]=='1' if stopped else None,
            context_retired=stopped[2]=='1' if stopped else None,votes_restored=stopped[3]=='1' if stopped else None)
        facts['ipa']['fault_routes_verified']=sorted(set(map(int,re.findall(r'p1ipa: invalid SMR, original FAULT route confirmed index=(\d+)',txt))))
        facts['ipa']['disabled_bank_verified']='p1ipa: inactive bank verified M=0 TTBR=0 FAULT=2 TLB=idle' in txt
        if ipa==6:
            import ipa_qmi
            wan=b'p1_wan=1' in cmd
            rf=int((d/'registration').read_text()) if (d/'registration').exists() else 0
            ipa_qmi.profile(' '.join(f.decode('ascii') for f in cmd),wan,rf)
            if rf:
                import registration
                facts['registration']=registration.evidence(txt,rf)
            check('installed_source' in facts and facts['installed_source']['data']=='ram','QMI source')
            facts['ipa']['qmi']=ipa_qmi.evidence(txt,wan)
        if b'p1_gsi=3' in cmd:
            import ipa_tables
            facts['ipa']['table_probe']=ipa_tables.evidence(txt)
        if b'p1_gsi=2' in cmd:
            import ipa_inputs
            facts['ipa']['pair_probe']=ipa_inputs.pair_evidence(txt)
        if b'p1_gsi=1' in cmd:
            probe=dict(complete='p1gsi: complete and SMMU fault-free' in txt)
            for key,names,expr in (
                ('rejected','channels events error',r'invalid capabilities channels=(\d+) events=(\d+) error=(0x[0-9a-f]+|0)'),
                ('registration','initial_log readback error_irq',r'init log=(0x[0-9a-f]+|0) readback=(0x[0-9a-f]+|0) error_irq=(\d+)'),
                ('event','channel type code pointer_match length',r'event chid=(\d+) type=(\d+) code=(\d+) ptr_match=(\d+) len=(\d+)'),
                ('capabilities','channels events busy',r'EE0 channels=(\d+) events=(\d+) busy=(\d+)'),
                ('nop','step completed code errors channel_state event_state hw_error',
                    r'NOP step=(\d+) completion=(\d+) code=(\d+) errors=(\d+) ch=(\d+) ev=(\d+) hw=(0x[0-9a-f]+|0)'),
                ('cleanup','released masks_restored channel_state event_state',r'release=(\d+) masks=(\d+) ch=(\d+) ev=(\d+)')):
                m=re.search(r'p1gsi: '+expr,txt)
                if m:probe[key]=dict(zip(names.split(),[int(v,0) for v in m.groups()]))
            facts['ipa']['gsi_probe']=probe
    if b'cpufreq=3' in cmd or (d/'audio-probe').exists():
        clocks=sorted(set(tuple(map(int,r)) for r in re.findall(r'cpufreq: OSM group (\d+) load (\d+)% row (\d+) \((\d+) MHz\)',txt)))
        floor=re.search(r'charge-power1 loader floor (\d+) MHz; partial little domain (\d+)/(\d+)',txt)
        facts['power_policy']=dict(adaptive=b'cpufreq=3' in cmd and b'power_policy=1' in cmd,
            cpu_loaded='cpufreq: load-scaled firmware LUT policy' in txt,
            loader_floor_mhz=int(floor[1]) if floor else None,
            observed_cpu_mhz={str(i):sorted(set(r[3] for r in clocks if r[0]==i)) for i in range(3)},
            accepted_gpu_mhz=sorted(set(map(int,re.findall(r'adreno-power: accepted (\d+) MHz',txt)))),
            gpu_failed='adreno-power: frequency request failed' in txt or 'adreno-power: no worker' in txt)
    if (d/'hall-probe').exists():
        level=int((d/'hall-probe').read_text())
        check(f'cam_hall={level}'.encode() in cmd,'hall level mismatch')
        fields=re.search(r'p1hall: ldoc8 enabled=(\d+) valid=(\d+)',txt)
        pins={k:dict(cfg=int(c),io=int(v),stable=bool(int(st))) for k,c,v,st in re.findall(r'p1hall: pin=(\d+) cfg=(\d+) io=(\d+) stable=(\d+)',txt)}
        facts['hall']=dict(level=level,ldoc8_enabled=int(fields[1]) if fields and fields[2]=='1' else None,pins=pins,
            read_only_complete='p1hall: read-only inspection complete, motor disabled' in txt)
        if level>=2:
            end=re.search(r'p1hall: stage=(\d+) ready=([01]) restore=([01]) motor=([01])',txt)
            if level in (11,12,13,14):
                end=re.search(r'p1hall: stage=('+str(level)+r') ready=([01]) restore=([01]) motor=([01])',txt)
            wia=re.search(r'p1hall: WIA rc=(\d+) match=([01])',txt)
            facts['hall'].update(wia_rc=int(wia[1]) if wia else None,wia_match=bool(wia and wia[2]=='1'),
                completed=bool(end and int(end[1])==(4 if 4<=level<=7 or level==10 else level) and end[2]=='1'),restored=bool(end and end[3]=='1'),
                motor_command=bool(int(end[4])) if end else None)
        if 4<=level<=7 or level==10:
            row=re.search(r'p1lift: calibration=(\d+) idle=(\d+) samples=(\d+) home=(\d+) changes=(\d+) span=(\d+) ms=(\d+) down=(\d+) restored=(\d+) idle_after=(\d+) motor=(\d+)',txt)
            if row:
                r=dict(zip(('calibration','idle','samples','home','changes','span_q10','elapsed_ms',
                            'powerdown','restored','idle_after','motor_command'),map(int,row.groups())))
                facts['hall']['stationary']=r
                facts['hall']['stationary_passed']=bool(facts['hall']['completed'] and
                    facts['hall']['restored'] and not facts['hall']['motor_command'] and
                    r['calibration']==r['idle']==r['powerdown']==r['restored']==r['idle_after']==1 and
                    r['samples']==r['home']==32 and 0<r['changes']<32 and r['span_q10']<128 and
                    r['elapsed_ms']>0 and not r['motor_command'])
        if 5<=level<=7 or level==10:
            row=re.search(r'p1guard: gates=(\d+) route=(\d+) slow=(\d+) fast=(\d+) cancel=(\d+) expiry=(\d+) ms=(\d+) off=(\d+) restored=(\d+) ok=(\d+) motor=(\d+)',txt)
            if row:
                r=dict(zip(('gates','route','slow','fast','cancel','expiry','elapsed_ms','off',
                            'restored','ok','motor_command'),map(int,row.groups())))
                facts['hall']['gated_pwm']=r
                facts['hall']['gated_passed']=bool(facts['hall'].get('stationary_passed') and
                    all(r[k]==1 for k in ('gates','route','slow','fast','cancel','expiry','off','restored','ok')) and
                    19<=r['elapsed_ms']<=30 and not r['motor_command'])
            else:facts['hall']['gated_passed']=False
        if level==14:
            import front_top
            w=front_top.result((d/'kernel.log').read_text(errors='replace') if facts['complete_final_log'] else '')
            w['passed']=bool(w['passed'] and facts['complete_final_log'] and facts['hall']['completed'] and
                             facts['hall']['restored'] and not facts['kernel_panic_in_received_log'])
            facts['hall']['from_top']=w
        if level==13:
            import front_return
            w=front_return.result((d/'kernel.log').read_text(errors='replace') if facts['complete_final_log'] else '')
            w['passed']=bool(w['passed'] and facts['complete_final_log'] and facts['hall']['completed'] and
                             facts['hall']['restored'] and not facts['kernel_panic_in_received_log'])
            facts['hall']['return_only']=w
        if level==12:
            import front_travel
            w=front_travel.analyse((d/'kernel.log').read_text(errors='replace') if facts['complete_final_log'] else '')
            w['passed']=bool(w['passed'] and facts['hall']['completed'] and facts['hall']['restored'] and
                             not facts['kernel_panic_in_received_log'] and facts['complete_final_log'])
            facts['hall']['travel']=w
        if level==11:
            import oem_lift
            w=oem_lift.waveform(txt)
            w['passed']=bool(w['passed'] and facts['hall']['completed'] and facts['hall']['restored'] and
                       not facts['hall']['motor_command'] and not facts['kernel_panic_in_received_log'] and facts['complete_final_log'])
            facts['hall']['oem_waveform']=w
        if level==10:
            import front_wake
            w=front_wake.result(txt)
            w['passed']=bool(w['passed'] and facts['hall']['gated_passed'] and
                             not facts['kernel_panic_in_received_log'] and facts['complete_final_log'])
            facts['hall'].update(wake=w,motor_command=w['motor_command'])
        if level==9:
            import lift_inputs
            w=lift_inputs.wave_result(txt)
            isolated='p1wire: isolated=1 before=1 disabled=1 after=1 motor=0' in txt
            checks=all(f'p1wire: after={i} stable=1 down=1 clean=1 gates=1 motor=0' in txt for i in (0,1))
            w.update(isolated_checks=isolated and checks)
            w['passed']=bool(w['passed'] and isolated and checks and facts['hall']['completed'] and
                     facts['hall']['restored'] and not facts['hall']['motor_command'] and
                     not facts['kernel_panic_in_received_log'] and facts['complete_final_log'])
            facts['hall']['waveform']=w
        if level==8:
            import lift_inputs
            facts['hall']['field']=lift_inputs.field_result(txt)
        if level==7:
            import lift_inputs
            w=lift_inputs.wave_result(txt)
            w['passed']=bool(w['passed'] and facts['hall']['gated_passed'] and
                             not facts['kernel_panic_in_received_log'] and facts['complete_final_log'])
            facts['hall']['waveform']=w
        if level==6:
            import lift_inputs
            pilot=lift_inputs.pilot_result(txt)
            pilot['passed']=bool(pilot['passed'] and facts['hall']['gated_passed'] and
                                 not facts['kernel_panic_in_received_log'] and facts['complete_final_log'])
            facts['hall'].update(pilot=pilot,motor_command=pilot['motor_command'])
        if level==3:
            import hall_inputs as hi
            rows=hi.table((hi.D/'hall_calidata.txt').read_bytes())
            conversions=sorted(set(tuple(map(int,x)) for x in re.findall(
                r'p1hall-private: index=(\d+) ms=(\d+) xyz=(-?\d+),(-?\d+),(-?\d+)',txt)))
            near=[]
            for i,ms,*pt in conversions:
                ds=[sum((x-y)**2 for x,y in zip(pt,row)) for row in rows[:10]]
                near.append(ds.index(min(ds)) if ds.count(min(ds))==1 else None)
            times=[v[1] for v in conversions]
            facts['hall'].update(samples=len(conversions),stamps_ms=times,nearest_indices=near,
                different_samples=len({r[2:] for r in conversions}),
                valid_sequence=([v[0] for v in conversions]==list(range(8)) and
                    all(a<b for a,b in zip(times,times[1:])) and 'p1hall: conversions=1 powerdown=1' in txt),
                powerdown=bool(re.search(r'p1hall: conversions=[01] powerdown=1',txt)))
    if (d/'audio-probe').exists():
        dsp,sound=map(int,(d/'audio-probe').read_text().split())
        check(f'adsp={dsp}'.encode() in cmd and (not sound or f'sound={sound}'.encode() in cmd),'audio command mismatch')
        facts['audio']=dict(adsp_requested=dsp,sound_requested=sound,
            steps_done=sorted(set(map(int,re.findall(r'adsp: step (\d+): done',txt)))),
            rejected=sorted(set(map(int,re.findall(r'adsp: (?:THE AUDIO DSP DID NOT COME UP: )?step (\d+)(?:: FAILED| failed)',txt)))),
            staged_complete=f'adsp: requested staged probe completed through step {dsp};' in txt,
            apr_ready='adsp: THE AUDIO DSP IS UP AND LINKED' in txt,
            wifi_gate_timeout='adsp: Wi-Fi proxy initialization not settled' in txt,
            no_writes='adsp: over after step 2; nothing written' in txt,
            shutdown=bool(re.search(r'adsp: the audio DSP is off:[^\n]*and TrustZone has shut it down',txt)) if dsp!=2 else None)
        ar=re.search(r'adsp: THE AUDIO DSP IS UP AND LINKED,[^\n]*node (\d+), (\d+) services',txt)
        facts['audio'].update(services=int(ar[2]) if ar else None,qrtr_hello='HELLO BOTH WAYS; the DSP is node' in txt,
            glink_apr_open='the channel "IPCRTR" is OPEN, "apr_audio_svc" OPEN' in txt)
        if sound:
            rev=re.search(r'tfa9874: revision=(0x[0-9a-f]+), recognized',txt)
            facts['audio'].update(port_clocks='sound: clock=QUAT MI2S; bit clock and frame sync RUN at the pins' in txt,
                codec_revision=rev[1] if rev else None,
                probe_registers=len(set(re.findall(r'tfa9874: read register (\S+) = ',txt))),
                probe_ended='tfa9874: probe ended, GPIO/reset restored; amplifier not enabled' in txt,
                stopped_short='sound: STOPPED SHORT' in txt,level_done='sound: LEVEL DONE' in txt,
                sound_cleanup="sound: everything of the sound's is stopped and put back" in txt,
                media_sink='sound: raphael iOS media sink connected' in txt,
                amp_started='sound: raphael media amplifier started' in txt,
                amp_fault=('tfa9874: stopping:' in txt or 'amplifier start failed' in txt or 'tfa9874: preparation failed' in txt),
                audible_playback_verified=False)
            periods=re.search(r'sound: (\d+) periods written, (\d+) given back \((\d+) with an error\), (\d+) underflows, in (\d+) ms: the DSP took (\d+) frames a second',txt)
            if periods:
                facts['audio']['stream']=dict(zip(('written','returned','errors','underflows','elapsed_ms','fps'),map(int,periods.groups())))
            if sound==4:
                for label,keys,pattern in (
                    ('session','category active speaker volume_milli error',r'category=(\d+) active=(\d+) speaker=(\d+) volume_milli=(\d+) err=(-?\d+)'),
                    ('player','prepared started duration_ms progressed_ms advances error',r'prepared=(\d+) started=(\d+) duration_ms=(\d+) progressed_ms=(\d+) advances=(\d+) err=(-?\d+)'),
                    ('closed','deactivated rc',r'closed=(\d+) rc=(-?\d+)')):
                    sample=re.search(r'K20/P1 playback '+pattern,txt)
                    if sample:facts['audio'][label]=dict(zip(keys.split(),map(int,sample.groups())))
                rows=sorted(set(tuple(map(int,x)) for x in re.findall(r'sound: raphael media ios=(\d+) fed=(\d+) peak=(\d+) back=(\d+) errors=(\d+) underflows=(\d+) on=(\d+) fault=(\d+)',txt)))
                amplifiers=sorted(set(int(v,16) for v in re.findall(r'tfa9874: AMPE requested, status=(0x[0-9a-f]+) state=',txt)))
                feed=re.search(r'sound: the feeder stops: (\d+) periods written \((\d+) could not be sent\), (\d+) given back \((\d+) with an error\), (\d+) underflows; from iOS (\d+) frames came, (\d+) went to the DSP',txt)
                if feed:
                    facts['audio']['feeder']=dict(zip(('submitted','failed','returned','errors','underflows','ios_frames','fed_frames'),map(int,feed.groups())))
                facts['audio'].update(board_readback='0x0c74 optimal + board speaker configuration read back; clocks stable;' in txt,
                    amp_status=amplifiers,engagement_and_clock=bool(amplifiers) and all(v&0x6080==0x6080 for v in amplifiers),
                    amp_starts=sorted(set(map(int,re.findall(r'sound: raphael media watcher stopped, starts=(\d+)',txt)))),
                    data_pin_changes=sorted(set(map(int,re.findall(r'sound: QUAT SD0 media data: (\d+) changes',txt)))),
                    amp_powered_down='tfa9874: amplifier powered down and reset, GPIO restored' in txt,
                    amp_idle='sound: raphael media idle, amplifier off' in txt,
                    watcher_stopped='sound: raphael media watcher stopped' in txt,
                    stream_samples=len(rows),media_last=dict(zip(('ios','fed','peak','returned','errors','underflows','on','fault'),rows[-1])) if rows else None,
                    nonzero_input=any(x[2]>0 for x in rows))
    if (d/'restart-state').is_file():
        scratch=(d/'restart-state').read_text().strip()
        facts['restart_source']='PM8150 Gen2 PON' if scratch.startswith('pon2-') else ('unavailable' if scratch=='unavailable' else 'IMEM')
        facts['restart_reason_recognized']=bool(re.fullmatch(r'pon2-(?:0[0145]|4[01])|normal|clear|bootloader',scratch))
    if facts['gestures']:
        live=sorted(d.glob('live-*.log'))
        milestones={}
        for p in live:
            body=p.read_bytes()
            for k,token in (('shell',b'System shell "com.apple.springboard" finished startup'),('warm',b'p1warm:'),('home',b'tl: p 1 0 32768 65207 at ')):
                if k not in milestones and token in body:milestones[k]=int(p.stem[5:])
        facts['first_seen_in_receiver_log_s']=milestones
        facts['scripted_six_complete']=len(facts['gestures'])==6 and all(g.get('first_new_present_ms') is not None and g['steps']>0
            and g['other_touch_downs']==0 for g in facts['gestures'])
    if data['ramdisk'] and (P/f'out/validated/ios-{n}/root-settings.apfs').exists():
        if 'p1name:' in txt:
            import settings_inputs
            facts['device_name_probe']=settings_inputs.name_evidence(txt)
        facts['bt_discovery_started']='[Server.Discovery] Bluetooth scan started' in txt
        facts['bt_discovery_scan_periods']=sorted(set(map(int,re.findall(r'\[Server\.Discovery\] Scanning for (\d+) scan periods',txt))))
        facts['bt_scan_events_received']=sorted(set((int(a),int(b)) for a,b in re.findall(r'Scanning stopped successfully[.]\s+(\d+) Advertising Events, (\d+) dropped',txt)))
        # USB logs overlap. Select the longest *single* ordered sequence
        # from the read-only Settings probe rather than merging repeated rings.
        pat=rb'K20/P1 panel target=-1 rc=0 cached=(\d+) backend=2 panel=(\d+) feedback=1 status=0 bt=\d+'
        samples=max((re.findall(pat,f.read_bytes()) for f in d.glob('*.log')),key=len,default=[])
        facts['settings_panel_observations']=[int(b) for a,b in samples]
        facts['settings_panel_cache_disagreements']=sum(a!=b for a,b in samples)
        facts['settings_panel_commands']=sorted(set(map(int,re.findall(r'HAKIOS BL: CoreBrightness level (\d+) fade',txt))))
        facts['preview_frames']=sum(struct.unpack_from('>II',p.read_bytes(),16)==(270,585) for p in d.glob('screen-*.png'))
        facts['settings_opened']=sorted(set(re.findall(r'battery_test: SpringBoard was asked to open prefs:root=(WIFI|Bluetooth|DISPLAY|BATTERY_USAGE): it does',txt)))
        facts['settings_refused']=sorted(set(re.findall(r'battery_test: SpringBoard was asked to open prefs:root=(WIFI|Bluetooth|DISPLAY|BATTERY_USAGE): it REFUSES',txt)))
    facts['timer_configured']=b'loader_return_after=' in data['cmdline']
    facts['af_identify_restored']='raphael-af: identify power/pin restore=1' in txt
    counts=re.findall(r'camera_avtest: (\d+) video device',txt)
    if counts:facts['avfoundation_devices']=sorted(set(map(int,counts)))
    bt_load=re.findall(r'raphael-bt: step 8: (\d+) ms in all',txt)
    if bt_load:facts['bt_download_ms']=sorted(set(map(int,bt_load)))
    if 'argv[1] = K20-P1-camera-cycles' in txt:
        import camera_cycles
        facts['camera_cycles']=camera_cycles.evidence(d)
    if 'argv[1] = K20-P1-gesture-preview' in txt:
        import camera_gestures
        facts['camera_gestures']=camera_gestures.evidence(d)
    facts['camera_focus_requested']='stream: focus: AutoFocusNow' in txt
    facts['camera_zoom_updates_seen']=sorted(set(map(float,re.findall(r'stream: zoom ([0-9]+[.][0-9]+)x',txt))))
    facts['max_av_pictures_in_complete_stop_line']=max([0]+[int(n) for n in re.findall(r'stream: stop \(\d+ frames, (\d+) pictures given\)',txt)])
    m=re.search(r'P1 UFS: system verified bytes=(\d+) extents=(\d+) crc=([0-9a-f]+) elapsed_ms=(\d+)',txt)
    if m:facts['local_system']=dict(bytes=int(m[1]),extents=int(m[2]),crc32=m[3],elapsed_ms=int(m[4]))
    if device_run:
        # Recovery only. Do not reconstruct a host log, counters or a transmitted
        # boot digest from the files that were intended to be sent.
        from ios_images import digest
        trial=P/f'out/validated/ios-{n}'
        jobs=(trial/'trial-args').read_text().splitlines()
        check(d.resolve()==d and facts.get('manual_return_verified') and
              facts.get('returned_store',{}).get('desktop') and facts['complete_final_log'] and
              jobs[:3]==['device','--installed',facts['installed_source']['package']] and
              jobs.count('--registration-audit')==1 and (d/'registration').read_text().strip()=='1' and
              b'P1 RAM: XNUP, no recovery, no block writes' in (d/'loader.log').read_bytes() and
              data['cmdline'].rstrip(b'\0') in (d/'kernel.log').read_bytes() and
              data['kernel']==(trial/'kernel.macho').read_bytes() and
              data['ramdisk']==(trial/'root-device.apfs').read_bytes(),'inconsistent device-only audit')
        manifest=(P/f'logs/sha-ios{n}.txt').read_text().splitlines()
        expected=sorted(f'{digest(p)}  ./{p.relative_to(trial)}' for p in trial.rglob('*') if p.is_file())
        check(sorted(manifest)==expected,'changed device audit inputs')
        facts.update(host_log_complete=False,host_timeouts=None,rejected_snapshots=None,
                     scheduled_return=None,android_automatic_return=None,manual_return_seen=None,embedded_boot=None,
                     archived_debug_boot_sha256=digest(trial/'ram/DEBUG/boot.img'),
                     kernel_log_sha256=digest(d/'kernel.log'),payload_sha256=digest(d/'ios.xnup'))
    out=ROOT/f'evidence/p1/ios-{n}.json'
    out.write_text(json.dumps(facts,indent=2)+'\n')
    print(n,stamp,'SB',facts['springboard_finished'],'GL',facts.get('gl'),'auto return',facts['scheduled_return'],'motion',[v.get('fps') for v in facts['gestures']])
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('runs',nargs='+')
    ap.add_argument('--device-run',help='recover an installed low-power audit with missing host log')
    a=ap.parse_args()
    check(not a.device_run or len(a.runs)==1,'one device audit at a time')
    for run in a.runs:extract(run,a.device_run)
