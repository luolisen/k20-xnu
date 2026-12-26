"""Replay the first continuous USB interval of an interactive run.

Absolute counters are snapshots, never added across overlaps. No addresses,
identifiers, credentials, quoted log text, URLs, pixels or file names in JSON.
"""
import argparse,hashlib,json,re,struct,subprocess
from pathlib import Path
import camera_cycles as cam
from gl_device import STAT
from snapshot import ROOT,PRIVATE,check
from pack_ram import P,unpack_xnup
from ios_images import digest
from store_recovery import write_json

LINK=re.compile(r'^P1link: tick=(\d+) enumerated=([01]) local4=(\d+) unicast4=(\d+) nonlocal6=(\d+) primary=(-?[01]) router=(-?[01]) dns=(-?\d+) signal_rc=(-?\d+) unit=(-?\d+) signal=(-?\d+) stats=([01]) packets=(\d+)/(\d+) bytes=(\d+)/(\d+) errors=(\d+)/(\d+)$',re.M)
VM=re.compile(r'^P1vm: tick=(\d+) rc=(-?\d+) words=(\d+) page=(\d+) free=(\d+) active=(\d+) inactive=(\d+) wired=(\d+) purgeable=(\d+) compressed=(\d+) pageouts=(\d+)$',re.M)
IP=re.compile(r'^P1ip: rx=([01]) arp=(\d+)/(\d+) dhcp=(\d+) dns=(\d+) syn=(\d+) sa=(\d+) rst=(\d+) data=(\d+) u443=(\d+) err=(\d+) nd=(\d+) other=(\d+)$',re.M)
NET=re.compile(r'^P1ip: up=([01]) sent=(\d+) received=(\d+) dropped=(\d+)/(\d+)$',re.M)
REQUEST=re.compile(r'^P1wifi: request wifid=([01]) type=(20|22|29) error=(-?\d+)$',re.M)
JOIN=re.compile(r'^P1wifi: join finished status=(-?\d+)$',re.M)
CHANGE=re.compile(r'^P1wifi: link status=(-?\d+) rssi=(-?\d+)$',re.M)
SIGNAL=re.compile(r'^P1wifi: rssi event=39 dbm=(-?\d+) status=(-?\d+)$',re.M)
IP_K='arp_request arp_reply dhcp dns_udp tcp443_syn tcp443_synack tcp443_rst tcp443_data udp443 icmp_error nd other'.split()
L_K='tick enumerated local4 unicast4 nonlocal6 primary router dns signal_rc unit dbm stats rx_packets tx_packets rx_bytes tx_bytes rx_errors tx_errors'.split()

def reads(directory,run):
    """Use the last independently fetched guard sample only after orderly return."""
    files=sorted(directory.glob('live-*.log'),key=lambda p:int(p.stem[5:]))
    check(files and all(p.resolve()==p and p.is_file() for p in files),'invalid observation')
    guard=directory/'before-stop.log'
    if guard.exists() or guard.is_symlink():
        original=run/guard.name
        check(guard.resolve()==guard and original.resolve()==original and guard.is_file() and
              original.is_file() and original.samefile(guard) and (run/'returned-store.json').is_file()
              and (run/'kernel.log').is_file() and (run/files[-1].name).samefile(files[-1]) and
              files[-1].stat().st_mtime_ns<guard.stat().st_mtime_ns<(run/'kernel.log').stat().st_mtime_ns,
              'unverified or out-of-order guard capture')
        files.append(guard)
    return files

def separated(t):
    """Recognize a complete bluetoothd profile log split around two entire
    kernel counters. Only restore line boundaries for parsing. The USB input
    and its coverage hash always refer to the unmodified stream."""
    pattern=re.compile(r'^(?P<head>\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{6}[+-]\d{4} bluetoothd\[\d+:\d+\] '
                       r'\[Server\.Core\] Registering ")(?P<rx>P1ip: rx=1 [^\n]{1,230})\n'
                       r'(?P<mid>Tethering Client" pr)(?P<net>P1ip: up=[01] [^\n]{1,160})\n'
                       r'(?P<end>ofile in NetworkConsumerService)$',re.M)
    def split(m):
        check(IP.fullmatch(m['rx']) and NET.fullmatch(m['net']),'incomplete interleaved counters')
        return m['head']+m['mid']+m['end']+'\n'+m['rx']+'\n'+m['net']
    return pattern.subn(split,t)

def separated_graphics(t):
    """An intact Adreno power message can interrupt the word 'failed'.
    Rejoin only the complete grammar of both records. Preserve every digit.
    The consumer separately checks monotonicity and allocation accounting.
    """
    pattern=re.compile(r'^(?P<head>P1gl: frame=\d+ live=\d+ peak=\d+ capacity=\d+ created=\d+ rebound=\d+ deleted=\d+ f)'
                       r'(?P<power>adreno-power: accepted \d+ MHz, worked \d+ us in \d+ us)\n'
                       r'(?P<end>ailed=\d+)$',re.M)
    def split(m):
        row=m['head']+m['end']
        check(STAT.fullmatch(row),'invalid GL statistics')
        return row+'\n'+m['power']
    return pattern.subn(split,t)

def continuous(files):
    parts=list(cam.sequences(files))
    check(parts and b'P1link: tick=0 ' in parts[0],'no contiguous startup')
    raw=parts[0]
    # Never infer coverage from later fragments, including a racing latest
    # prefix that has no following USB read to confirm it.
    t=raw[:raw.rfind(b'\n')+1].decode('utf8','replace').replace('\r','')
    t,recovered=separated(t)
    t,graphics=separated_graphics(t)
    coverage=dict(segments=len(parts),analysed_bytes=len(raw),analysed_sha256=hashlib.sha256(raw).hexdigest(),
        ignored_segment_lengths=[len(x) for x in parts[1:]],entire_live_history=len(parts)==1)
    if recovered:coverage["intact_counters_inside_profile_logs"]=recovered*2
    if graphics:coverage['intact_power_messages_inside_gl_rows']=graphics
    return t,coverage

def associations(t):
    """Measure stalled traffic only inside uninterrupted link-up intervals.

    Differences here are bounds between two samples, not individual packet
    matches. Never join the counters across an association or a missing span.
    """
    changes=list(CHANGE.finditer(t))
    out=[]
    for idx,m in enumerate(changes):
        if int(m[1])!=1:continue
        stop=changes[idx+1] if idx+1<len(changes) else None
        block=t[m.end():stop.start() if stop else len(t)]
        packets=[tuple(map(int,v.groups())) for v in IP.finditer(block)]
        # A link event can land in the middle of a three-line snapshot.
        if packets and packets[0][0]==1:packets.pop(0)
        if packets and not packets[-1][0]:packets.pop()
        pairs=list(zip(packets[::2],packets[1::2]))
        row=dict(up_number=len(out)+1,initial_dbm=int(m[2]),end_status=int(stop[1]) if stop else None,
            snapshots=len(pairs),firmware_down=block.count('native ath10k firmware DOWN'),
            firmware_crash=block.count('firmware crashed!'),scan_completions=block.count('K20/P1 WLAN scan status='))
        for k,x,y in [('dns',4,4),('https_open',5,6),('ipv6_nd',11,11)]:
            if not pairs:continue
            a,b=pairs[-1]
            first=next(i for i,(_,v) in enumerate(pairs) if v[y]==b[y])
            row[k]=dict(first_tx=pairs[0][0][x],first_rx=pairs[0][1][y],last_tx=a[x],last_rx=b[y],
                        tx_after_last_rx_sample=a[x]-pairs[first][0][x],
                        following_intervals_without_rx=len(pairs)-1-first)
        out.append(row)
    return out

def parse(t):
    def records(rx,marker):
        rows=[tuple(map(int,m.groups())) for m in rx.finditer(t)]
        check(len(rows)==t.count(marker),'unparsed or interleaved '+marker)
        return rows
    links=records(LINK,'P1link:');vm=records(VM,'P1vm:')
    gl=records(STAT,'P1gl: frame=')
    if 'P1av: begin AVC 420v charts=2' in t:
        # The independent chart process and backboardd each own an EAGL
        # context. Exclude only the unique, balanced fixture account.
        probe=(16,0,2,64,32,0,32,0)
        check(gl.count(probe)==1 and t.count('P1av: done completed=2')==1 and
              t.index('P1av: begin AVC 420v charts=2')<t.index('P1gl: frame=16 live=0 peak=2 capacity=64 ')<
              t.index('P1av: done completed=2'),'ambiguous chart context')
        gl.remove(probe)
    check(all(x[0]<y[0] and all(x[j]<=y[j] for j in (2,3,4,5,6,7))
              for x,y in zip(gl,gl[1:])),'graphics reset or mixed contexts')
    chk=records(REQUEST,'P1wifi: request');joins=[int(m[1]) for m in JOIN.finditer(t)]
    change=records(CHANGE,'P1wifi: link');signals=records(SIGNAL,'P1wifi: rssi')
    check(len(chk)+len(joins)+len(change)+len(signals)==t.count('P1wifi:'),'unparsed radio event')
    check(links and vm and [a[0] for a in links]==list(range(len(links))) and
        [a[0] for a in vm]==list(range(len(vm))) and 0<=len(links)-len(vm)<=1,'link or VM sample gap')
    check(all(x[1]==0 and x[3]>0 for x in vm),'VM read failed')
    check(all(-128<dbm<0 for dbm,rc in signals),'invalid signal')
    check(all(0<=x[1]<=x[2]<=x[3] and x[4]-x[6]==x[1] for x in gl),'unbalanced texture table')
    net=records(NET,'P1ip: up=');packets=records(IP,'P1ip: rx=')
    check(len(net)*2==len(packets) and len(net)*3==t.count('P1ip:') and
          [m[1] for m in re.finditer(r'^P1ip: (rx=0|rx=1|up=)',t,re.M)]==['rx=0','rx=1','up=']*len(net),
          'incomplete packet snapshots')
    for direction in (0,1):
        series=packets[direction::2]
        check(all(row[0]==direction for row in series) and
              all(all(x<=y for x,y in zip(a,b)) for a,b in zip(series,series[1:])),'reversed packet counter')
    check(all(all(x<=y for x,y in zip(a[1:],b[1:])) for a,b in zip(net,net[1:])),'network counter reset')
    routes=[dict(zip(L_K,x)) for x in links if x[1] and x[3] and x[5]==x[6]==1 and x[7]>0]
    good=[x for x in routes if x['stats'] and not x['signal_rc'] and -128<x['dbm']<0]
    rssi=[a for a,b in signals if not b]
    switches=[m.start() for m in CHANGE.finditer(t) if int(m[1])==1]
    after=t[switches[-1]:] if switches else ''
    result=dict(associations=associations(t),
        firmware_down=t.count('native ath10k firmware DOWN'),firmware_ready=t.count('native ath10k firmware READY'),
        deferred_recovery_rc=[int(v) for v in re.findall(r'^wifi: deferred firmware recovery: (-?\d+)$',t,re.M)],
        link_samples=len(links),route_samples=len(routes),route_with_rssi=len(good),
        last_route=routes[-1] if routes else None,first_route=routes[0] if routes else None,
        successive_route_ticks=bool(routes and len(routes)==1+routes[-1]['tick']-routes[0]['tick']),
        request_source_type_error=chk,join_status=joins,link_status_rssi=change,
        down_after_last_up=sum(int(m[1])!=1 for m in CHANGE.finditer(after)),
        signal_events=len(signals),post_failures=len(signals)-len(rssi),
        signal_min_max_dbm=[min(rssi),max(rssi)] if rssi else None,
        network_snapshots=len(net),last_driver_totals=dict(zip(
             'up sent received dropped_out dropped_in'.split(),net[-1])) if net else None,
        last_protocol_totals={key:dict(zip(IP_K,packets[idx][1:])) for key,idx in [('out',-2),('in',-1)]} if net else None,
        firmware_crash_messages=t.lower().count('firmware crashed'),
        transmit_fail_messages=t.lower().count('failed to transmit packet'),
        vm=dict(samples=len(vm),min_free_pages=min(x[4] for x in vm),page_bytes=vm[-1][3],
            max_compressed_pages=max(x[9] for x in vm),first_pageouts=vm[0][10],last_pageouts=vm[-1][10]),
        gl=dict(samples=len(gl),peak=max((x[2] for x in gl),default=None),max_capacity=max((x[3] for x in gl),default=None),
            last_frame=gl[-1][0] if gl else None,max_failed=max((x[-1] for x in gl),default=None),
            allocation_failure_lines=t.count('P1gl: allocation failed'),old_table_full=t.count('more textures with IOSurfaces'),
            shader_failure_lines=t.count('A SHADER DOES NOT COMPILE')),
        media_abnormal_exits=len(re.findall(cam.MEDIA_CRASH,t)),
        app_store_spawned=len(re.findall(r'Successfully spawned AppStore\[\d+\]',t)),
        store_missing_services={k:len(re.findall(r'failed lookup: name = com\.apple\.'+re.escape(k)+
            r',[^\n]*requestor = AppStore\[\d+\], error = 3:',t)) for k in
            ('fairplayd','fairplayd.versioned','locationd.synchronous','locationd.registration','commcenter.xpc')})
    return result

def green(path):
    b=path.read_bytes()
    check(b.startswith(b'\x89PNG\r\n\x1a\n') and struct.unpack_from('>II',b,16)==(270,585),'different frame dimensions')
    raw=subprocess.check_output(['ffmpeg','-nostdin','-v','error','-i',path,'-frames:v','1','-pix_fmt','rgb24','-f','rawvideo','-'])
    check(len(raw)==270*585*3,'bad renderer capture')
    def area(first,end):
        a=raw[first*270*3:end*270*3]
        dominant=sum(g>=64 and g>=r+45 and g>=b+45 for r,g,b in zip(a[::3],a[1::3],a[2::3]))
        return dict(first_row=first,end_exclusive=end,samples=len(a)//3,green_dominant=dominant)
    return dict(source='manually inspected stable 4x4 scanout subsample',geometry=[270,585],
        condition='G >= 64 and G - R >= 45 and G - B >= 45',video=area(63,215),
        above=area(0,63),below=area(215,585))

def report(n):
    doc=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    run=PRIVATE/'runs'/doc['run'];obs=PRIVATE/'observations'/str(n)
    check(doc['manual_return_verified'] and doc['returned_store']['installed_slot_verified'] and
          doc['installed_source']['data']=='ram' and not doc['kernel_panic_in_received_log'],'unexpected boot')
    blob=unpack_xnup((run/'ios.xnup').read_bytes())
    check(hashlib.sha256(blob['kernel']).hexdigest()==doc['kernel_sha256'] and
          hashlib.sha256(blob['ramdisk']).hexdigest()==doc['root_sha256'] and
          b'wifi_loud=1' in blob['cmdline'].rstrip(b'\0').split(),'different wireless trial')
    files=reads(obs/'log',run)
    check(files and all((obs/'log'/f.name).is_file() and f.samefile(obs/'log'/f.name)
        for f in run.glob('live-*.log')),'missing original USB read')
    t,coverage=continuous(files)
    result=dict(trial=n,run=run.name,kernel_sha256=doc['kernel_sha256'],root_sha256=doc['root_sha256'],
        coverage=coverage,**parse(t),limits=[
        'First verified interval only. No totals are added across snapshots or missing spans.',
        'Packets on a port do not prove a particular application transaction or network identity.',
        'Instantaneous interface stats, ICMP error traffic and driver drops are separate counters.',
        'Per-link suffixes measure enqueued outbound traffic after the last sampled RX increase, not matched queries or on-air delivery.',
        'Peak table use and VM pressure do not establish the cause of an individual bad layer.'])
    if n==119:
        browser=(obs/'browser-063024.png').read_bytes()
        check(browser.startswith(b'\x89PNG\r\n\x1a\n') and struct.unpack_from('>II',browser,16)==(1080,2340)
            and result['signal_events'] and result['route_with_rssi'] and
            all(result['last_protocol_totals'][k]['tcp443_data']>0 for k in ('out','in')),'missing observed link')
        result['manual_observations']=dict(source='user report and local review of private screenshots',
            browser_search_results_and_thumbnails=True,status_bar_filled_arcs=True,app_store_usable_reported=False,
            app_store_failure_cause_known=False,images_included=False)
        result['inline_video']=green(obs/'media-063212.png')
        import camera_exit
        result['ram_preview_stop']=camera_exit.inspect(n)
    write_json(ROOT/f'evidence/p1/field-link-{n}.json',result)
    return result
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('trial',type=int)
    data=report(ap.parse_args().trial)
    print({k:data[k] for k in ('route_samples','join_status','signal_events','last_driver_totals','gl','coverage')})
