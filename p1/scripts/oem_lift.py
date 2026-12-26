"""Bounded Raphael OEM motion profile, built from this unit's private DT and immutable sources."""
import argparse,json,os,re,struct
from pathlib import Path
from snapshot import check,ROOT,PRIVATE
from store_recovery import write_json
from ios_images import digest,verified
from pack_ram import P,S
import board_refs as refs,front_survey as survey,front_wake,lift_inputs as lift

TREE=lift.C/'root-device'
MARKER='raphael-oem-lift'
PROFILE=ROOT/'evidence/p1/oem-lift-inputs.json'
def profile():
    record=front_wake.inputs()
    cfg=lift.provenance()['settings']
    d=json.loads((ROOT/'evidence/p1/ios-140.json').read_bytes())
    w=d['hall']['wake']
    check(d['run']=='20261220T104737Z' and d['returned_store']['installed_slot_verified'] and
          d['manual_return_verified'] and not d['kernel_panic_in_received_log'] and w['complete'] and
          w['idle'] and w['pilot']['off'] and w['pilot']['restored'] and w['extra_stationary_samples']==32 and
          not w['waveform_observed'] and w['pilot']['legs'][0]['elapsed_ms']==5 and not w['pilot']['legs'][1]['command'],
          'unexpected prior wake result')
    src=refs.source('drivers/misc/drv8846.c').read_text()
    pwm=refs.source('drivers/pwm/pwm-qti-lpg.c').read_text()
    header=refs.source('include/uapi/misc/drv8846.h').read_text()
    def order(text,tokens):
        at=-1
        for token in tokens:
            check(token in text[at+1:],'missing driver sequence '+token)
            at=text.index(token,at+1)
    timer=src.split('static enum hrtimer_restart pwm_hrtimer_handler(',1)[1].split('\n}',1)[0]
    order(timer,['case SPEEDUP:', 'mctrl->state = FULLSTEAM;', 'duration_ms = mctrl->high_duration_ms;',
          'mctrl->pwm_setting.period_ns = mctrl->high_period_ns;', 'mctrl->pwm_setting.duty_ns = mctrl->high_period_ns >> 1;',
          'if (mctrl->direction == DOWN)', 'duration_ms += DELTAMS;', 'case FULLSTEAM:', 'mctrl->state = SLOWDOWN;',
          'duration_ms = mctrl->rampdown_duration_ms;', 'mctrl->pwm_setting.period_ns = mctrl->rampdown_period_ns;',
          'mctrl->pwm_setting.duty_ns = mctrl->rampdown_period_ns >> 1;', 'case SLOWDOWN:', 'mctrl->state = STILL;',
          'mctrl->pwm_setting.duty_ns = 0;', 'schedule_work(&mctrl->pwm_apply_work);'])
    order(pwm.split('static int qpnp_lpg_pwm_enable(',1)[1],['REG_LPG_PWM_SYNC, LPG_PWM_VALUE_SYNC',
        'qpnp_lpg_set_glitch_removal(lpg, true)','qpnp_lpg_pwm_src_enable(lpg, true)'])
    order(pwm.split('static int qpnp_lpg_set_pwm_config(',1)[1],['REG_LPG_PWM_SIZE_CLK, mask, val',
        'REG_LPG_PWM_FREQ_PREDIV_CLK, mask, val','REG_LPG_PWM_VALUE_LSB, val',
        'REG_LPG_PWM_VALUE_MSB, mask, val','REG_LPG_PWM_SYNC, val'])
    check('tmp = (u64)duty_ns << pwm_config->pwm_size;' in pwm and
          'pwm_value = (u16)div64_u64(tmp, period_ns);' in pwm and
          re.search(r'#define LPG_PWM_EN_GLITCH_REMOVAL_MASK\s+BIT\(5\)',pwm) and
          re.search(r'#define LPG_EN_LPG_OUT_BIT\s+BIT\(7\)',pwm),'invalid PWM field definitions')
    for name,val in [('UP',1),('DOWN',0),('DELTAMS',5)]:
        check(re.search(r'^#define\s+'+name+r'\s+'+str(val)+r'\s*$',header,re.M),'motor UAPI '+name)
    rates=[cfg[k+'-pwm-period-ns'] for k in ('rampup','high','rampdown')]
    durations=[cfg[k+'-duration-ms'] for k in ('rampup','high','rampdown')]
    check(durations==[50,720,50] and rates==[625000,52083,625000] and cfg['step-mode']==2,'wrong actuator profile')
    record.pop('absolute_limit_ms')
    record.pop('safety')
    record.update(pwm_blob=refs.FILES['drivers/pwm/pwm-qti-lpg.c'],direction_output_up_down=[0,1],
        periods_ns=rates,high_interval_ms_down_extra=5,duty_ns=[n//2 for n in rates],
        rise_ms=durations,fall_ms=[durations[0],durations[1]+5,durations[2]],first_trial=140,
        independent_deadlines=True,automatic_retries=0,wireless_workload=False,
        scope='Matched timing inputs and prior passive reference. No movement or physical result inferred.')
    return record

def marker():
    doc=profile()
    return b'RPTRVL01'+struct.pack('<7I',*doc['periods_ns'],*doc['rise_ms'],doc['high_interval_ms_down_extra'])

def prepare(path):
    check(path==TREE/'fw' and path.resolve()==path and path.is_dir(),'requires local diagnostic volume')
    for name,data in ((lift.NAME,survey.packet()),(MARKER,marker())):
        out=path/name
        with out.open('xb') as f:f.write(data)
        out.chmod(0o600)
        check(out.read_bytes()==data,'OEM input readback')
    write_json(PROFILE,profile())
    print('Raphael DT, Xiaomi timer stages, PWM re-enable and independent parked reference verified')
def verify(image=False):
    check(json.loads(PROFILE.read_bytes())==profile(),'changed profile')
    for name,data in ((lift.NAME,survey.packet()),(MARKER,marker())):
        out=TREE/'fw'/name
        check(out.resolve()==out and out.is_file() and out.stat().st_mode&0o777==0o600 and
              out.read_bytes()==data,'changed OEM input')
    check(not any((TREE/'bin'/name).exists() for name in ['stream-test','net-check','radio-open']) and
          (TREE/'etc/rc.jobs').read_bytes()==(ROOT/'p1/src/rc-device').read_bytes(),'unexpected workload')
    if image:
        from store_root import matches_image
        check(matches_image(TREE,verified('root-device')),'wrong OEM motion diagnostic volume')
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('action',choices=['prepare','verify']);ap.add_argument('folder',type=Path,nargs='?')
    a=ap.parse_args()
    if a.action=='prepare':prepare(a.folder.absolute())
    else:verify(True)

STAGES=re.compile(r'^p1oem: stage=(\d+) n=(\d+) high=(\d+) first_us=(\d+) rise=(\d+) fall=(\d+) period=(\d+) duty=(\d+) ok=([01]) motor=([01])$',re.M)
GATES=re.compile(r'^p1oem: gates=([01]) timers=([01]) mode=([01]) waveform=([01]) low=([01]) motor=([01])$',re.M)
def waveform(t):
    rows=[dict(zip('stage samples high first_us rises falls period_ns duty_permille valid motor'.split(),map(int,r)))
          for r in sorted(set(STAGES.findall(t)))]
    checks=list(set(GATES.findall(t)))
    complete=[v['stage'] for v in rows]==[0,1,2] and len(checks)==1
    verified=bool(complete and checks==[('1','1','1','1','1','0')] and all(
        0<v['high']<v['samples']<=8192 and v['first_us']<27000 and 9<=v['rises']<=22 and
        v['rises']-1<=v['falls']<=v['rises'] and v['valid'] and not v['motor'] and
        400<=v['duty_permille']<=600 and abs(v['period_ns']-ns)*20<=ns
        for v,ns in zip(rows,(640000,53333,640000))))
    return dict(complete=complete,stages=rows,passed=verified)

def full_inputs():
    """Mode 12 requires the captured transition experiment on the identical APFS."""
    verify(True)
    record=json.loads((ROOT/'evidence/p1/ios-141.json').read_bytes())
    v=record['hall']
    src=PRIVATE/'runs'/record['run']
    trace=(src/'kernel.log').read_bytes().decode('utf8','replace').replace('\r','')
    check(record['run']=='20261220T105250Z' and record['manual_return_verified'] and
          record['installed_source']['data']=='ram' and record['returned_store']['installed_slot_verified'] and
          not record['kernel_panic_in_received_log'] and record['complete_final_log'] and
          record['root_sha256']==digest(verified('root-device')) and v['level']==11 and not v['motor_command'] and
          v['restored'] and v['oem_waveform']['passed'] and waveform(trace)==v['oem_waveform'],
          'no verified low-gate transition sequence')
    k=(S/'build/artifacts/kernel.macho').read_bytes()
    check(all(x in k for x in (b'p1oem: stage=',b'p1travel: ready=',b'p1travel-private: leg=',b'p1_cycle')),
          'missing calibrated travel support')
    return True

def cycle_args(args,dest,small):
    tokens=args.split()
    check(small.name=='root-device.apfs' and (dest/'from-store.json').is_file() and
          (dest/'front-cycle').resolve()==dest/'front-cycle' and
          (dest/'front-cycle').read_bytes()==b'xiaomi-141\n' and
          not any((dest/k).exists() for k in ('use-var','lab.map','kernel-from-store','ram-join','hall-watch','audio-probe')) and
          all(tokens.count(k)==1 for k in ('cam=5','cam_session=1','cam_hall=12','ufs_write=0',
                                            'p1_rmtfs=1','modem=0','adsp=0','ipa_preboot=2')) and
          len(tokens)==len({k.split('=')[0] for k in tokens}) and
          not any(v.startswith(('cam_front','p1_bus=','var_hfs=','loader_return_after=','p1_cycle=',
                                'p1_join=','p1_hobs=','mic=','p1_slim=')) for v in tokens),
          'unexpected OEM cycle boot profile')
    return args+' p1_cycle=1'
