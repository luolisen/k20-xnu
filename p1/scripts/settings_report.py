"""Repeatable OCR on private scanout captures. Only retain UI flags and digests."""
import argparse,json,re,subprocess,tempfile
from pathlib import Path
from snapshot import ROOT,PRIVATE,check
from ios_images import digest
from store_recovery import write_json

def report(n):
    check(re.fullmatch(r'[0-9]{2,3}',n),'trial id')
    d=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_text())
    check(d['installed_source']['data']=='ram' and d['complete_final_log'] and
          d['returned_store']['installed_slot_verified'] and d['springboard_finished'] and
          not d['kernel_panic_in_received_log'],'incomplete Settings trial')
    path=PRIVATE/'runs'/d['run']
    frames=sorted(path.glob('screen-*.png'))
    check(path.resolve()==path and len(frames)==d['screens_received'] and
          all(f.resolve()==f and re.fullmatch(r'screen-\d+\.png',f.name) for f in frames),'private captures')
    with tempfile.TemporaryDirectory() as w:
        tool=Path(w)/'screen-terms'
        subprocess.run(['xcrun','swiftc','-O',ROOT/'p1/src/screen-terms.swift','-o',tool],check=True)
        tool_sha=digest(tool)
        rows=[]
        for frame in frames:
            # Avoid retaining the recognizer's working set across display changes.
            try:row=subprocess.check_output([tool,frame],text=True,timeout=8).strip()
            except (subprocess.TimeoutExpired,subprocess.CalledProcessError):row=''
            rows.append(row)
    checks=[]
    for f,row in zip(frames,rows,strict=True):
        if not row:continue
        name,width,height,kind,lines,*quoted=row.split()
        check(name==f.name and kind=='lines','OCR record')
        # Only keep matches from the pane header and the status under the switch.
        top=[term.split('=',1)[1].split('/') for term in quoted if int(term.split('=')[0])<26]
        pane=next((k for k in ('bluetooth','wi-fi','brightness','battery') if any(k in group for group in top)),None)
        if not pane:continue
        item=dict(t_seconds=int(f.stem.split('-')[1]),private_png_sha256=digest(f),pane=pane,
                  review='macOS Vision on private iOS scanout',width=int(width),height=int(height))
        if pane=='bluetooth':
            status=[g for g in top if 'discoverable' in g]
            item.update(discoverable_text=bool(status),name_shows_null=any('null' in g for g in status),
                        raphael_shown=any('raphael' in g for g in status))
        checks.append(item)
    name=d.get('device_name_probe',{})
    out=dict(run=d['run'],root=d['root_sha256'],ram_only=True,screen_checks=checks,ocr_tool_sha256=tool_sha,pairing_attempted=False,
        stored_name_checked=name.get('preferences_readback',False),initialization_applied=name.get('initialization_applied',False),
        panel_cache_differences=d['settings_panel_cache_disagreements'],panel_readbacks=d['settings_panel_observations'],
        settings_accepted=d['settings_opened'],snapshots=len(frames),ocr_unavailable=sum(not r for r in rows),rejected_snapshots=d['rejected_snapshots'])
    check(checks,'no OCR evidence, retry with a working host recognizer')
    write_json(ROOT/f'evidence/p1/settings-{n}.json',out)
    print('frames',len(frames),'name confirmed at',[r['t_seconds'] for r in checks if r.get('raphael_shown')],
          'preferences read back',out['stored_name_checked'],'panel readings',len(out['panel_readbacks']),
          'mismatches',out['panel_cache_differences'])
    return out
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('trial')
    report(ap.parse_args().trial)
