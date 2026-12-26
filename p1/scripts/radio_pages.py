"""Fixed, opt-in Settings workload for the RAM wireless trial only."""
import os,re
from snapshot import ROOT,check
from ios_images import digest
from pack_ram import P
BASE=(ROOT/'p1/src/rc-audio').read_bytes()+b'/redwood/bin/stream-test &\n'
NET=BASE+b'/redwood/bin/net-check &\n'
PAGES=('wifi','bluetooth','wifi','display')
ROOTS=('WIFI','Bluetooth','WIFI','DISPLAY')
def jobs():
    lines=['/redwood/bin/rwtouch wait 45 swipe 0.5 0.995 0.50 0.35 290']
    for i,delay in enumerate((8,135,60,130)):
        lines.extend([f'/redwood/bin/rwtouch wait {delay}',f'/redwood/bin/radio-open {i}'])
    return NET+('\n'.join(lines)+'\n').encode()
def verify(tree,expected):
    action=tree/'etc/rc.jobs';binary=tree/'bin/radio-open'
    check(action.resolve()==action and action.is_file() and os.path.lexists(binary)==expected,'wrong Settings workload')
    if expected:
        check(action.read_bytes()==jobs() and binary.is_file() and binary.resolve()==binary and
              digest(binary)==digest(P/'out/probes/radio-open') and
              all((tree/'bin'/name).is_file() and not (tree/'bin'/name).is_symlink()
                  for name in ('battery_test','rwtouch','net-check','stream-test')),
              'unexpected settings commands or binary')
    else:check(b'radio-open' not in action.read_bytes(),'unexpected Settings commands')
def analyse(t):
    marker='p1ui-owner: guarded RAM input ready'
    taken='p1ui-owner: physical input, script disabled'
    rows=list(re.finditer(r'^P1page: n=(\d+) allowed=([01])$',t,re.M))
    check(t.count(marker)==1 and t.count(taken)<=1 and len(rows)<=4 and t.count('P1page:')==len(rows),
          'unexpected Settings guard or action history')
    owner=t.find(taken)
    check(owner<0 or owner>t.index(marker),'invalid ownership history')
    result=[]
    for i,m in enumerate(rows):
        check(int(m[1])==i and m.start()>t.index(marker),'unscheduled Settings command')
        check(owner<0 or m.start()<owner or m[2]=='0','Settings request after physical takeover')
        end=rows[i+1].start() if i+1<len(rows) else len(t)
        block=t[m.end():end]
        launches=re.findall(r'^battery_test: SpringBoard was asked to open prefs:root=(\w+): (.+)$',block,re.M)
        check(len(launches)<=1 and (not launches or (m[2]=='1' and launches[0][0]==ROOTS[i])),
              'unexpected Settings destination or guard mismatch')
        counts=[int(x) for x in re.findall(r'^lx: THE DRIVER IS ASKED TO SCAN (\d+) channels,',block,re.M)]
        result.append(dict(page=PAGES[i],guard_allowed=m[2]=='1',
            accepted_by_springboard=launches==[(ROOTS[i],'it does')],
            driver_requests_by_channel_count={str(n):counts.count(n) for n in sorted(set(counts))},
            scan_completions=block.count('K20/P1 WLAN scan status='),
            successful_scans=block.count('K20/P1 WLAN scan status=0 '),
            firmware_down=block.count('native ath10k firmware DOWN'),
            request_results=len(re.findall(r'^P1path: n=',block,re.M))))
    return dict(physical_takeover=taken in t,windows=result,all_requested=len(rows)==len(PAGES)
                and all(x['guard_allowed'] for x in result),
                all_accepted=len(rows)==len(PAGES) and all(x['accepted_by_springboard'] for x in result),
                scope='Windows start at the guarded URL request. Foreground state and time on screen are not inferred.')
if __name__=='__main__':
    import sys
    sys.stdout.buffer.write(jobs())
