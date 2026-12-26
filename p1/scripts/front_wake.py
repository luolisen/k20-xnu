"""Provenance and verification of the opt-in, short-stroke RAM commissioning test."""
import argparse,json,os,re,struct
from pathlib import Path
from snapshot import ROOT,PRIVATE,check
import front_survey as survey,lift_inputs as lift,board_refs as refs
from ios_images import digest,verified
from pack_ram import P,S
from store_recovery import write_json

TREE=lift.C/'root-audio'
TARGET=TREE/'fw'/lift.NAME
TI='https://www.ti.com/lit/ds/symlink/drv8846.pdf'

def inputs():
    lift.provenance()
    lift.check_wave_inputs()
    gate=lift.check_gate_inputs()
    for n,run in ((50,'20261219T223543Z'),(51,'20261219T224331Z'),(54,'20261219T225233Z')):
        d=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
        h=d['hall']
        check(d['complete_final_log'] and not d['kernel_panic_in_received_log'] and d['run']==run and
              d['returned_store']['installed_slot_verified'] and h['restored'],'unexpected motor history')
        raw=(PRIVATE/'runs'/run/'kernel.log').read_bytes().decode('utf-8','replace')
        if n==50:
            check(h['stationary_passed'] and h['gated_passed'] and not h['motor_command'] and
                  'p1guard: gates=1 route=1 slow=1 fast=1 cancel=1 expiry=1 ms=20 off=1 restored=1 ok=1 motor=0' in raw,
                  'unsound timeout proof')
        elif n==51:
            old=h['pilot']
            check(old==lift.pilot_result(raw) and not old['passed'] and old['trip']==6 and old['off'] and
                  old['restored'] and old['powerdown'] and old['sensor_cleanup'] and old['legs'][0]['elapsed_ms']<=48 and
                  not old['legs'][1]['command'],'check prior commissioning result')
        else:
            w=lift.wave_result(raw)
            check(w['passed'] and w['measurements']==h['waveform']['measurements'] and h['waveform']['passed'] and
                  h['waveform']['isolated_checks'] and not h['motor_command'],'isolated GPIO readback proof')
    src=refs.source('drivers/misc/drv8846.c').read_text()
    func=src.split('void drv8846_move(',1)[1].split('\n}',1)[0]
    order=['gpio_dir, (dir == UP) ? 0 : 1','gpio_sleep, 1)','mctrl->pwm_setting.period_ns = mctrl->rampup_period_ns;',
           'schedule_work(&mctrl->pwm_apply_work);']
    check([func.index(x) for x in order]==sorted(func.index(x) for x in order) and
          all(x in src for x in ('gpio_mode0, (mctrl->step_mode & 0x01)','gpio_mode1, (mctrl->step_mode & 0x02)',
               'gpio_pwren, 1)','gpio_sleep, 0)')),'unverified mode, supply or STEP ordering')
    return dict(source_revision=gate['source_revision'],driver_blob=refs.FILES['drivers/misc/drv8846.c'],
        datasheet=TI,datasheet_revision='SLLSEK2A',sections=['6.5','7.3.2 table 2','7.4'],mode=2,
        minimum_wait_us=1000,requested_wait_us=1100,watchdog_ms=20,absolute_limit_ms=48,
        physical_source_run=survey.RUN,raw_factory_rows_changed=False,synthetic_samples=False,
        previous_gates=50,previous_stall=51,previous_loopback=54,
        safety='No automatic retry. Fresh stationary and low STEP checks. Motion does not establish full travel.')

def prepare(path):
    check(path==TREE/'fw' and path.resolve()==path and path.is_dir(),'requires RAM audio root')
    record=inputs()
    data=survey.packet()
    with TARGET.open('xb') as f:f.write(data)
    TARGET.chmod(0o600)
    check(TARGET.read_bytes()==data,'incorrect parked reference')
    write_json(ROOT/'evidence/p1/front-wake-inputs.json',record)
    print('RAM short stroke bound to survey 139, previous timeout and waveform records verified')

def verify(image=False):
    check(TARGET.is_file() and TARGET.resolve()==TARGET and TARGET.stat().st_mode&0o777==0o600 and
          TARGET.read_bytes()==survey.packet(),'changed or missing RAM reference')
    check(json.loads((ROOT/'evidence/p1/front-wake-inputs.json').read_bytes())==inputs(),'driver provenance changed')
    if image:
        from store_root import matches_image
        check(matches_image(TREE,verified('root-audio')),'rendered RAM root and active APFS disagree')
        k=(S/'build/artifacts/kernel.macho').read_bytes()
        check(all(x in k for x in (b'p1wake: check=',b'p1wake: complete=',b'p1wake-private: i=',b'p1pilot: timers=')),
              'wrong kernel for sequenced wake')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('folder',type=Path,nargs='?')
    folder=p.parse_args().folder
    if folder:prepare(folder.absolute())
    else:verify(True)

def result(text):
    """Retain failures, raw axes stay private. A requested pulse is not a measured edge."""
    def unique(pattern):
        hits=set(re.findall(pattern,text,re.M))
        return next(iter(hits)) if len(hits)==1 else ()
    pilot=lift.pilot_result(text)
    end=unique(r'^p1wake: complete=([01]) idle=([01])$')
    header=unique(r'^p1wake: check=(\d+) span=(\d+) samples=(\d+)$')
    traces=set(re.findall(r'^p1wake: leg=([01]) low=([01]) power_us=(\d+) sleep_us=(\d+) quiet=([01]) pulse=([01]) rises=(\d+) falls=(\d+) edge_us=(\d+) after=([01])$',text,re.M))
    legs=[dict(zip('leg low power_us sleep_us quiet pulse rises falls edge_us low_after'.split(),map(int,v))) for v in sorted(traces)]
    history=sorted(set(tuple(map(int,v)) for v in re.findall(
        r'^p1wake-private: i=(\d+) phase=(\d+) xyz=(-?\d+),(-?\d+),(-?\d+)$',text,re.M)))
    if not end or not header or [v['leg'] for v in legs]!=[0,1] or not pilot['complete']:
        return dict(complete=False,passed=False,motor_command=pilot['motor_command'])
    n,span,count=map(int,header)
    axes_ok=([x[0] for x in history]==list(range(count)) and count<=40 and all(x[1]<5 and
        any(x[2:]) and all(-32768<=v<=32767 for v in x[2:]) for x in history))
    table=list(struct.iter_unpack('<3h',survey.packet()[8:-4]))[:10]
    comparisons={}
    if axes_ok:
        for phase in range(5):
            locations=[survey.locate(table,row[2:])[2] for row in history if row[1]==phase]
            if locations:comparisons[str(phase)]=dict(count=len(locations),mean_q10=round(sum(locations)/len(locations),2),
                span=max(locations)-min(locations))
    complete=bool(axes_ok and n<=32 and all(legs[i]['pulse']<=p['command'] for i,p in enumerate(pilot['legs'])))
    passed=complete and pilot['passed'] and end==('1','1') and n==32 and 0<span<=20 and all(
        v['low']==v['quiet']==v['pulse']==v['low_after']==1 and v['rises']==2 and v['falls']==1 and
        1000<=v['power_us']<=2500 and 1000<=v['sleep_us']<=2500 and 0<v['edge_us']<=2400 for v in legs)
    return dict(complete=complete,passed=passed,motor_command=pilot['motor_command'],idle=end[1]=='1',
        extra_stationary_samples=n,extra_span_q10=span,step=legs,position_windows=comparisons,pilot=pilot,
        waveform_observed=any(v['rises'] and v['falls'] for v in legs),full_travel_commanded=False)
