#!/usr/bin/env python3
"""Recompute the installation and boot chain from the host journals and phone logs.
No USB access. Does not treat a mount, prepared package or emulator as a boot.
"""
import argparse, json, re
from pathlib import Path
from snapshot import PRIVATE, ROOT, check
from store_layout import STORE
from ios_images import digest
import store_live as live
import store_manage as mg
import store_recovery as media
import store_package as pkg
import store_transfer as tx
import recovery_archive as arc

def valid(s):
    check(isinstance(s,str) and re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',s),'invalid run timestamp')
    return s

def check_journal(doc, jobs):
    check('completed' in doc and doc['started']<=doc['completed'] and
          all(doc['started']<=i['time']<=doc['completed'] for i in doc['events']),
          'operation still open or invalid times')
    raw=dict(doc)
    raw.pop('completed')
    check(media.Journal.progress(raw,jobs)==(len(jobs),False),'unverified write')
    check([e['time'] for e in doc['events']]==sorted(e['time'] for e in doc['events']),
          'journal order')

def validate_session(r, prior, closed, *, after_tail=False):
    live.verify_start(r,prior)
    methods=('cold-after-console-truncation',) if after_tail else (
          'installed-boot','cold-reset','observed','return-from-diagnostic')
    check(r['no_host_payload'] and r['boot_method'] in methods,'unrecognized start type')
    check(not r['audio_fault'] and not r['automatic_tone'],'unexpected audio state')
    if closed:
        live.clean_stop(r)
        check(r['host_power_ack'],'no host shutdown acknowledgement')
    else:
        check(not r['orderly'] and not r['final_log'],'unexpected end of observed boot')
    return r['data'][1]

def recovered_console(d,r,prior,operation):
    """Offline replay of store_tail's recovery evidence. This never authorizes a reboot."""
    import store_tail,hashlib
    run=valid(d.name)
    live.verify_start(r,prior)
    check(d==PRIVATE/'runs'/run and d.resolve()==d and r['boot']==run and
          r['package']==operation['package'] and r['slot']==operation['slot'] and
          r['boot_method'] in ('installed-boot','cold-reset','observed','return-from-diagnostic') and
          not r['audio_fault'] and not r['automatic_tone'] and not r['host_power_ack'],
          'unexpected recovered boot')
    for name in ('kernel.log','before-stop.log','refetch-0.log','refetch-1.log','result.txt',
                 'request-stop','interactive-returned','use-var','installed-package','token-ok'):
        check((d/name).is_file() and (d/name).resolve()==d/name,'missing return evidence '+name)
    check(not any((d/n).exists() for n in ('interactive','request-detach','interrupt-camera',
              'ios.xnup','from-store.json','local.map','lab.map')),'unexpected recovery state')
    raw=(d/'kernel.log').read_bytes()
    result=(d/'result.txt').read_text().strip()
    witness=store_tail.verify(raw,(d/'before-stop.log').read_bytes(),result,r)
    last=max(d.glob('live-*.log'),key=lambda p:int(p.stem[5:]))
    check(last.resolve()==last and (d/'request-stop').stat().st_mtime<=last.stat().st_mtime and
          all(p.read_bytes()==raw for p in (last,d/'refetch-0.log',d/'refetch-1.log')),
          'truncated capture not independently reproduced')
    record=ROOT/f'evidence/p1/store-live-{run}.json'
    check(record.resolve()==record and json.loads(record.read_bytes())==r,'different original live record')
    witness.update(boot=run,package=r['package'],operation=operation['operation'],counter=r['data'][1],
                   original_record_sha256=hashlib.sha256(record.read_bytes()).hexdigest(),same_staged_console=True)
    path=ROOT/f'evidence/p1/store-tail-{run}.json'
    check(path.resolve()==path and json.loads(path.read_bytes())==witness,'different recorded recovery')
    return witness

def verify_successor(witness,r,operation,closed):
    check(closed and r['boot']>witness['boot'] and operation['operation']==witness['operation'] and
          r['package']==witness['package']==operation['package'] and r['slot']==operation['slot'],
          'recovery requires a completed same-slot restart')
    return validate_session(r,witness['counter'],True,after_tail=True)

def check_operation(op, archive):
    d=STORE/'operations'/valid(op)
    doc=mg.load(d/'journal.json')
    action=doc['action']
    check(doc['operation']==op and doc['rollback']==archive and doc['source']==(mg.PRE/'.target').read_text()
          and action in ('install','update','select','refresh'),'wrong operation')
    name=valid(doc['package'])
    base,meta=pkg.verify(name)
    frozen=mg.session_state(name,archive)
    check(doc['baseline']['protected']==mg.load(arc.ARCHIVE/archive/'protected/verification.json')['hashes'],
          'protected partitions differ from final recovery snapshot')
    if action=='install':
        check(not doc['previous'] and op==frozen['operation'] and name==frozen['package'],'not the initial transaction')
        jobs=tx.install_order(tx.package_jobs(base,meta,True))
    else:
        _,old=pkg.verify(valid(doc['previous']),False)
        mg.verify_pair(old,meta,action!='select')
        _,jobs=mg.update_plan(action,tx.package_jobs(base,meta))
        if action=='refresh':
            reuse=doc['baseline']['reused_system']
            _,inactive=pkg.verify(valid(reuse['package']),False)
            check(reuse==mg.reuse_proof(old,meta,inactive),'different reused system')
        check(doc['baseline'].get('headers') and all(j.name!='seed' for j in jobs),'new seed on upgrade')
    check_journal(doc,jobs)
    proof=mg.load(ROOT/f'evidence/p1/store-{action}-{op}.json')
    check(proof['operation']==op and proof['action']==action and proof['package']==name and proof['rollback']==archive and
          proof['verified_gpt_luns']==6 and proof['protected_partitions_match']==len(media.PROTECTED) and
          proof['complete'] and proof['boot_sha256_verified'] and proof['hfsx_headers_valid'] and
          proof['slot_guards_checked'] and proof['recovery_unchanged'] and
          proof['aggregate_readback_bytes']==sum(j.size for j in jobs) and
          proof['writes']==[dict(kind=j.name,bytes=j.size,slot=j.slot) for j in jobs] and
          (action=='install' or proof['hfsx_headers_preserved']),'operation proof differs')
    return dict(operation=op,package=name,action=action,slot=meta['record']['slot'],previous=doc['previous'],
                verified=doc['completed'],readback_bytes=proof['aggregate_readback_bytes'])

def discover():
    """Collect completed journals and monitored local boots only, excluding idle inspections."""
    state=mg.load(STORE/'last-completed.json')
    check(state['complete'] and state['action']!='restore','no active installed history')
    archive=valid(state['rollback'])
    ops=[]
    for path in sorted((STORE/'operations').glob('*/journal.json')):
        doc=mg.load(path)
        if doc['rollback']!=archive:continue
        check('completed' in doc and doc['operation']==path.parent.name,'incomplete transaction')
        ops.append(valid(path.parent.name))
    check(ops and ops[-1]==state['operation'],'latest operation not recorded')
    runs=[]
    for marker in sorted((PRIVATE/'runs').glob('*/installed-package')):
        d=marker.parent
        if d.name<ops[0] or not (d/'method').exists():continue
        check((d/'token-ok').is_file(),'unconfirmed start '+d.name)
        runs.append(valid(d.name))
    check(runs,'no installed runs')
    return ops,runs

def detached_boundary(d,r,prior,operation):
    """An observed start followed by a handoff. This never certifies a stop."""
    name=valid(d.name)
    check(d==PRIVATE/'runs'/name and d.resolve()==d and r['boot']==name and
          (d/'detached').is_file() and (d/'result.txt').read_text().strip().startswith('running ') and
          not any((d/f).exists() for f in ('interactive','request-stop','kernel.log','before-stop.log',
                'request-detach','interactive-returned','ios.xnup','from-store.json')) and
          not any(r[k] for k in ('host_power_ack','orderly','clean','final_log','io')),
          'not an unmonitored handoff')
    end=valid((d/'detached').read_text().strip())
    check(end>=name and r['package']==operation['package'] and r['slot']==operation['slot'],
          'wrong detached operation')
    record=ROOT/f'evidence/p1/store-live-{name}.json'
    check(record.resolve()==record and mg.load(record)==r,'handoff evidence changed')
    return dict(boot=name,detached=end,operation=operation['operation'],slot=r['slot'],package=r['package'],
                counter=validate_session(r,prior,False),orderly_stop_observed=False,record_sha256=digest(record))

def resume_boundary(witness,r,operation,closed):
    check(closed and r['boot']>witness['detached'] and operation['operation']==witness['operation'] and
          operation['package']==witness['package']==r['package'] and
          operation['slot']==witness['slot']==r['slot'] and r['boot_method']=='observed' and
          len(r['data'])==3 and r['data'][0]>=witness['counter'],'require completed independent observation on same slot')
    count=validate_session(r,r['data'][0],True)
    return count,dict(**witness,next_observed_boot=r['boot'],next_counter=count,
                      unobserved_increments=r['data'][0]-witness['counter'],
                      last_counter_on_disk=r['data'][0],unobserved_health='unknown')

def audit(ops,runs,active=False,with_recovered_history=False,segmented=False):
    check(not segmented or with_recovered_history,'segmentation is an offline history report only')
    check(ops and runs and ops==sorted(set(ops)) and runs==sorted(set(runs)),'order or duplicate IDs')
    start=mg.load(STORE/'operations'/valid(ops[0])/'journal.json')
    archive=valid(start['rollback'])
    actions=[check_operation(op,archive) for op in ops]
    check(actions[0]['action']=='install','first entry must be initial install')
    for prev,cur in zip(actions,actions[1:]):
        check(prev['package']==cur['previous'] and prev['verified']<=cur['operation'],'inconsistent update chain')
    counter=0;boots=[];used=set();recovered=[];pending=None;boundary=None;gaps=[]
    for run in runs:
        d=PRIVATE/'runs'/valid(run)
        check(d.resolve()==d and (d/'installed-package').is_file(),'missing local run')
        prior=[q for q in actions if q['verified']<=run]
        check(prior,'no completed installation at boot')
        operation=prior[-1]
        check(not any(q['operation']<=run<q['verified'] for q in actions),'overlapping boot and writes')
        r=live.summary(d)
        check(r['package']==operation['package'] and r['slot']==operation['slot'],'booted other package')
        closed=run!=runs[-1] or not active
        tail=ROOT/f'evidence/p1/store-tail-{run}.json'
        if boundary is not None:
            check(not tail.exists() and pending is None and boundary['counter']==counter,'overlapping gap')
            counter,gap=resume_boundary(boundary,r,operation,closed)
            gaps.append(gap);boundary=None
        elif pending is not None:
            check(not tail.exists() and pending['counter']==counter,'overlapping console recovery')
            counter=verify_successor(pending,r,operation,closed)
            recovered.append(dict(**pending,verified_same_slot_restart=run))
            pending=None
        elif with_recovered_history and tail.is_file():
            check(closed and run!=runs[-1],'a truncated boot needs a subsequent completed restart')
            pending=recovered_console(d,r,counter,operation)
            counter=pending['counter']
        elif segmented and closed and run!=runs[-1] and not r['final_log'] and (d/'detached').exists():
            boundary=detached_boundary(d,r,counter,operation)
            counter=boundary['counter']
        else:
            counter=validate_session(r,counter,closed)
        used.add(operation['operation'])
        boots.append(dict(run=run,package=r['package'],slot=r['slot'],counter=counter,
                 method=r['boot_method'],desktop=True,fd640=True,touch=True,clock=True,
                 wifi_interface=r['en0'],bt_powered=r['bt'],sim_ready=r['sim_ready'],
                 audio_sink=r['audio_sink'],orderly_stop=closed and pending is None and boundary is None,io=r['io']))
    check(pending is None and boundary is None and used==set(ops),'missing boot after operation or recovery')
    report=dict(operations=actions,boots=boots,rollback=archive,verified_counter=counter,
                persisted_pattern_bytes=2097189,host_payloads=0,cable_disconnected_tested=False,
                device_android_restore_tested=False)
    prefix='store-accept'
    if with_recovered_history:
        prefix='store-history'
        report.update(recovered_consoles=recovered,complete_orderly_logs=sum(b['orderly_stop'] for b in boots),
                      active_last=active,all_orderly_logs_complete=not active and not recovered and not gaps)
    if segmented:
        prefix='store-segments'
        report.update(unmonitored_intervals=gaps,unobserved_increments=sum(g['unobserved_increments'] for g in gaps),
                      observed_starts=len(boots),only_observed_sessions_certified=True)
    path=ROOT/f'evidence/p1/{prefix}-{runs[-1]}.json'
    media.write_json(path,report)
    print('verified',len(actions),'transactions and',len(boots),'observed local boots, counter',counter)
    if segmented:print('detached intervals',len(gaps),'unobserved increments',report['unobserved_increments'])
    if with_recovered_history:
        print('complete orderly stops',report['complete_orderly_logs'],'truncated with separate evidence',len(recovered))
    return report

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--ops',nargs='+')
    ap.add_argument('--runs',nargs='+')
    ap.add_argument('--discover',action='store_true',help='use the whole current installation history')
    ap.add_argument('--active',action='store_true',help='last boot still running with no shutdown evidence')
    ap.add_argument('--with-recovered-history',action='store_true',
                    help='separate historical audit of truncated consoles with an independent same-slot restart')
    ap.add_argument('--segmented',action='store_true',help='report offline handoffs separately, require closed same-slot return')
    a=ap.parse_args()
    if a.discover:
        if a.ops or a.runs:ap.error('choose discovery or explicit IDs')
        a.ops,a.runs=discover()
    if not a.ops or not a.runs:ap.error('provide --discover or both --ops and --runs')
    if a.segmented and not a.discover:ap.error('segmented audit requires full discovery')
    audit(a.ops,a.runs,a.active,a.with_recovered_history,a.segmented)
