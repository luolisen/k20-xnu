"""Revalidate both edges against the recorded XNU input and scanout traces."""
import argparse,json
from snapshot import ROOT,PRIVATE,check
from ios_images import digest
from pack_ram import P
from store_recovery import write_json
import ui_timings

ROUTE=['next','drag','back','drag','back','drag','back','previous','today','close','next','reopen','back']
def read(n):
    check(1<=n<=999,'trial range')
    trial=P/f'out/validated/ios-{n}'
    doc=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    args=(trial/'trial-args').read_text().splitlines()
    spec=['perf','--installed',doc['installed_source']['package'],'--profile','perf','--rtc','--adaptive']
    if '--installed-kernel' in args:
        origin=json.loads((ROOT/f"evidence/p1/store-build-{doc['installed_source']['package']}.json").read_bytes())
        check(doc['kernel_sha256']==origin['kernel_sha256'] and
              (PRIVATE/'runs'/doc['run']/'kernel-from-store').read_text().strip()==origin['package'],
              'kernel not pinned to selected slot')
        spec.append('--installed-kernel')
    check(args==spec
          and doc['installed_source']['data']=='ram' and doc['returned_store']['installed_slot_verified']
          and doc['returned_store']['package']==doc['installed_source']['package']
          and doc['manual_return_verified'] and not doc['timer_configured'] and doc['complete_final_log']
          and doc['coreanimation_fd640'] and doc['springboard_finished'] and doc['gt9886_ready']
          and not any(doc[k] for k in ('kernel_panic_in_received_log','heartbeat_lost','screens_received','host_timeouts'))
          and not doc['gl']['errors'] and not doc['touch']['errors'] and not doc['touch']['downs']
          and digest(trial/'kernel.macho')==doc['kernel_sha256']
          and digest(trial/'root-perf.apfs')==doc['root_sha256'],'not a verified isolated desktop run')
    ui=ui_timings.evidence(PRIVATE/'runs'/doc['run'])
    ui.update(run=doc['run'],root_sha256=doc['root_sha256'])
    check(json.loads(json.dumps(ui))==json.loads((ROOT/f'evidence/p1/ui-{n}.json').read_bytes()),
          'UI evidence differs from replay')
    rows=ui['motion']
    check(ui['verified'] and ui['both_edges'] and not ui['scene_images'] and
          [r['kind'] for r in rows]==ROUTE and
          all(r['contacts_valid'] and r['gated'] and r['swaps']>1 and 'dispatch_ms' in r for r in rows),
          'incomplete desktop route')
    for r in rows:
        if r['kind'] in ('drag','reopen') and ui['trace']:
            p=r.get('trajectory',{})
            check(p and p['count']>1 and p['leading']==[0] and p['positive_steps']>0,'missing library trajectory')
    return doc,ui

def summary(n,q):
    doc,ui=q
    motions=[]
    for row in ui['motion']:
        if row['kind'] not in ('drag','today','reopen','close'):continue
        item={k:row[k] for k in ('kind','present_ms','longest_precommit_ms','median_ms','max_ms','swaps','skipped_ids')}
        if 'trajectory' in row:
            item['trajectory']={k:row['trajectory'][k] for k in ('count','moving_gap_ms','negative_steps','max_step')}
        motions.append(item)
    return dict(trial=n,run=doc['run'],root=doc['root_sha256'],trace=ui['trace'],
                preparation=ui['preparation'],today=ui['today_preparation'],measurements=motions)

def compare(trials):
    check(len(trials)==len(set(trials)) and 2<=len(trials)<=8,'need distinct runs')
    combined=[read(n) for n in trials]
    ref,ui=combined[0]
    for doc,u in combined[1:]:
        check(all(doc[k]==ref[k] for k in ('kernel_sha256','boot_sha256','installed_source')) and
              u['page_range']==ui['page_range'] and
              [(r['before'],r['after'],r['samples']) for r in u['motion']]==
              [(r['before'],r['after'],r['samples']) for r in ui['motion']],'different hardware or gestures')
    result=dict(kernel=ref['kernel_sha256'],source=ref['installed_source'],actions=ROUTE,
                same_trace=all(u['trace']==ui['trace'] for d,u in combined),
                runs=[summary(n,q) for n,q in zip(trials,combined)],scene_images=False,
                visual_correctness_measured=False,display_measurement='whole-screen swaps after ready')
    write_json(ROOT/('evidence/p1/ui-compare-'+'-'.join(map(str,trials))+'.json'),result)
    return result
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('trials',type=int,nargs='+')
    for row in compare(ap.parse_args().trials)['runs']:
        print('verified both edges',row['trial'],[(r['kind'],r['present_ms'],r['max_ms']) for r in row['measurements']])
