"""Evidence for reception, timing, concurrent tracking, and the RAM client.
Only IDs from the published constellation enum are retained. A sample count
is never a distinct-satellite count. No location enters the evidence file.
"""
import re
from snapshot import check
import loc_reference

NAMES=('GPS','GALILEO','SBAS','COMPASS','GLONASS','BDS','QZSS','NAVIC')

def shutdown(text,terminal,enabled):
    """Report the complete RAM stop separately from protocol success.
    Terminal duplicates are excluded by dual_dsp_device.finish. Retain faults
    even for captures that predate the orderly shutdown path.
    """
    marker='--- the host asked for the end of the run: back to the loader ---'
    check(text.count(marker)==1,'missing or repeated manual stop')
    before,after=text.split(marker)
    first='P1quit: orderly=1 phase=0'
    last='P1quit: drained=1 phase=1'
    check(not 'P1quit:' in before and (enabled or 'P1quit:' not in after),'unexpected diagnostic shutdown')
    def fault_count(s):
        return len(re.findall(r'exited due to SIG(?:SEGV|BUS|ILL|ABRT|TRAP)\b',s))
    device='adreno: the run is about to end: the GPU is given back'
    ordered=[first,'P1recv: published=','P1loc: done=','P1sensor: done=10 clean=1',last,
             'vfs_unmountall(system) end','CPU halted',device]
    # XNU's kprintf-only VFS/halt records live in the message buffer.
    # Do not fabricate their order by concatenating it with the console.
    _,sep,ring=terminal.partition('\n--- kernel message buffer ---\n')
    check(sep and '== END OF LOG ==' in ring,'incomplete kernel log')
    found=[ring.find(x) for x in ordered]
    fault_before=fault_count(before);fault_after=fault_count(after)
    if enabled==2:
        # These two loader markers are written to the raw console only.
        # The intervening driver messages also have timestamps in kmsg.
        names=['P1quit: deferred_gpu=1 phase=0',*ordered[1:4],
               'P1pair: joined=1 active=0 link=0 held=0','adsp: the audio DSP is off:',last,device]
        ordered_ring=[name for name in names if not name.startswith('P1quit:')]
        def unique_order(s,tags):
            return all(s.count(k)==1 for k in tags) and all(s.index(a)<s.index(b) for a,b in zip(tags,tags[1:]))
        correct=unique_order(after,names) and unique_order(ring,ordered_ring)
        clean=bool(correct and not (fault_before or fault_after) and after.count('P1quit:')==2 and
            'STILL AT WORK' not in after and 'P1 power: orderly request' not in terminal and
            'panic(cpu' not in text and 'CPU halted' not in ring and 'WAITING_ON_QUIESCE' not in after)
        return dict(requested=2,drain_completed=last in after,gpu_last=correct,halted='CPU halted' in ring,
            faults_before_stop=fault_before,faults_during_stop=fault_after,ram_return_verified=clean,
            backboardd_segv=bool(re.search(r'com\.apple\.backboardd \[\d+\][^\n]*exited due to SIGSEGV',after)),
            scope='RAM loader return with DSPs drained before Adreno. No HFSX unmount or OS shutdown requested.')
    clean=bool(enabled and not (fault_after or fault_before) and
               after.count('P1quit:')==2 and all(ring.count(x)==1 for x in ordered) and
               all(after.count(x)==1 for x in (*ordered[:5],device)) and
               all(0<=a<b for a,b in zip(found,found[1:])) and
               'P1 power: orderly request' not in terminal and 'panic(cpu' not in text)
    return dict(requested=enabled,drain_completed=last in after,halted='CPU halted' in ring,
        gpu_after_halt=0<=found[-2]<found[-1],faults_before_stop=fault_before,
        faults_during_stop=fault_after,backboardd_segv=bool(re.search(
            r'com\.apple\.backboardd \[\d+\][^\n]*exited due to SIGSEGV',after)),
        orderly_verified=clean)

def verify_units():
    h=loc_reference.source('location_service_v02.h')
    c=loc_reference.source('LocApiV02.cpp')
    for num,name in enumerate(NAMES,1):
        check(re.search(r'eQMI_LOC_SV_SYSTEM_'+name+r'_V02\s*=\s*'+str(num)+r'\s*,',h),'unexpected constellation ID')
    check(re.search(r'uint16_t CNo;\s*/\*\*<   Carrier to noise ratio at antenna\.[^*]+Scale -- 0\.1\b',h) and
          'measurementData.carrierToNoiseDbHz = gnss_measurement_info.CNo/10.0;' in c,'unexpected C/N0 scale')
    return loc_reference.REV

def reception(sky,rows,terminal,summary,systems,series):
    check(0<=sky['track_systems']<=255 and 0<=summary['systems']<=255 and
          all(0<=r['tracking']<=terminal['tracked'] and 0<=r['signal']<=terminal['signal'] and
              r['tracking']+r['searching']<=r['visible'] for r in rows),'invalid tracked or searching list')
    check(max((r['tracking'] for r in rows),default=0)==terminal['tracked'] and
          max((r['signal'] for r in rows),default=0)==terminal['signal'],'unobserved peak')
    # The kernel reports the first new nonzero track, every new peak and
    # every tenth list. Count only fully observed consecutive lists, never
    # interpolate tracking through a missing sample.
    first=next((r['list'] for r in rows if r['tracking']),None)
    if first is not None:
        check(sky['track_lists']<=terminal['lists']-first+1,'impossible coverage since first track')
    check(len([x for x in rows if x['tracking']])<=sky['track_lists'] and
          len([x for x in rows if x['signal']])<=sky['signal_lists'],'sample total exceeds terminal count')
    support=[x for x in systems if x['entries']]
    check(sum(r['entries'] for r in systems)==summary['entries'] and
          sum(r['fresh'] for r in systems)==summary['fresh'] and
          max((r['peak10'] for r in systems),default=0)==summary['peak10'] and
          all(1<=r['system']<=8 and (r['entries'] or not r['peak10']) and 0<=r['peak10']<=65535
              for r in systems),'per-constellation observations disagree')
    prev={}
    for row in [*series,summary]:
        for k in ('entries','tracked','fresh','nonzero','peak10','clock','metrics'):
            check(0<=prev.get(k,0)<=row[k],'counter moved backwards')
        check(max(row['tracked'],row['fresh'],row['nonzero'])<=row['entries'] and
              bool(row['nonzero'])==bool(row['peak10']) and
              not prev.get('systems',0)&~row['systems'],'invalid measurement progress')
        prev=row
    first_obs=next((r['meas'] for r in series if r['fresh']),None)
    check(bool(first_obs)==bool(summary['fresh']),'first fresh measurement missing')
    return dict(source_revision=verify_units(),first_tracked_list=first,
        first_fresh_message=first_obs,tracking_lists=sky['track_lists'],signal_lists=sky['signal_lists'],
        all_lists_since_first_tracked=bool(first and sky['track_lists']==terminal['lists']-first+1),
        maximum_simultaneous_tracked=terminal['tracked'],with_signal_peak=terminal['signal'],
        tracked_systems=[n for i,n in enumerate(NAMES) if sky['track_systems']&(1<<i)],
        measurements=[dict(system=NAMES[x['system']-1],observations=x['entries'],fresh=x['fresh'],
            code_lock=x['code'],bit_edge=x['edge'],known_ms=x['ms'],peak_db_hz=x['peak10']/10.0 if x['peak10'] else None)
            for x in support],carrier_to_noise_peak_db_hz=summary['peak10']/10.0 if summary['peak10'] else None,
        qualified_fixes=terminal['fixes'],distinct_satellites=None)

def client(rows,totals,gnss):
    check(rows and rows[0]==dict(begin=1,abi=1,requests=0) and
          list(totals)==['published','accepted','rejected','cleared'] and totals['cleared']==1,
          'unpaired GNSS receiver start or teardown')
    terminal=gnss['terminal'];meas=gnss['measurement_summary']
    check(0<=totals['published']<=terminal['reports'] and
          0<=totals['accepted']<=terminal['fixes'] and
          0<=totals['rejected']<=terminal['fixes']-totals['accepted'],'invalid GNSS publication counts')
    status=None;samples=[];last={};wait=0
    for row in rows[1:]:
        if 'services' in row:
            check(status is None and row in (dict(services=1,queried=1),dict(services=0,queried=1)),
                  'unexpected CoreLocation service report')
            status=bool(row['services']);continue
        if 'waiting' in row:
            check(list(row)==['waiting','seen'] and row['waiting']>wait and 0<=row['seen']<=totals['published'],
                  'invalid GNSS wait')
            wait=row['waiting'];continue
        check(list(row)=='sample sequence missed reports lists tracking signal entries fresh peak10 fixes valid objects rejected clock_rejects'.split(),
              'malformed or failed GNSS client')
        for k in ('sample','sequence','reports','lists','missed','entries','fresh','peak10','fixes','objects','rejected','clock_rejects'):
            check(row[k]>=last.get(k,0)+(k in ('sample','sequence','reports')),'GNSS counters regressed')
        check(row['sequence']==row['sample']+row['missed']<=totals['published'] and
              row['sequence']<=row['reports']<=terminal['reports'] and row['lists']<=terminal['lists'] and
              0<=row['tracking']<=terminal['tracked'] and 0<=row['signal']<=terminal['signal'] and
              0<=row['fresh']<=row['entries']<=meas['entries'] and row['fresh']<=meas['fresh'] and
              row['peak10']<=meas['peak10'] and row['valid'] in (0,1) and
              row['objects']+row['rejected']==last.get('objects',0)+last.get('rejected',0)+row['valid'] and
              row['objects']+row['rejected']<=totals['accepted'] and row['clock_rejects']<=totals['rejected'] and
              row['objects']+row['rejected']+row['clock_rejects']<=row['fixes']<=terminal['fixes'],
              'GNSS client counters differ from modem or kernel')
        samples.append(row);last=row
    check(samples and samples[0]['sample']==1,'no GNSS samples at client')
    return dict(terminal=totals,checkpoints=len(samples),last_checkpoint=last,
        observed_tracking_peak=max(r['tracking'] for r in samples),services_enabled=status,
        observed_peak_db_hz=max((r['peak10']/10 for r in samples if r['peak10']),default=None),
        cllocation_objects_checked=last['objects'],permission_requested=False,position_logged=False,
        corelocation_provider_verified=False)

def paired(t,gnss,has_client):
    from gnss_device import records
    reports=records(t,'P1reader');summary=records(t,'P1recv')
    check(has_client==bool(reports) and len(summary)==int(has_client),'unexpected RAM reader profile')
    if not has_client:return {}
    check(t.count('$ /redwood/bin/p1-gnss')==1,'unexpected GNSS client launch count')
    return dict(receiver=client(reports,summary[0],gnss))

def channels(rows,summary,systems):
    """Conserve measurement and gain counts by constellation and signal type."""
    headers=[x for x in rows if 'channels' in x]
    check(len(headers)==1 and list(headers[0])==['channels','overflow'] and
          0<=headers[0]['channels']<=16 and headers[0]['overflow']==0,'incomplete channel inventory')
    records=[x for x in rows if 'band' in x or 'gain' in x]
    count=headers[0]['channels']
    check(len(records)==2*count,'missing signal summary')
    names=loc_reference.verify_channels()
    found=[];keys=set()
    for j in range(count):
        row,gain=records[j*2:j*2+2]
        check(list(row)=='band sys tagged lo hi blocks entries fresh code edge ms peak10'.split() and
              list(gain)=='gain valid min max normal high low other'.split() and
              row['band']==gain['gain']==j and 1<=row['sys']<=8 and row['tagged'] in (0,1) and
              0<=row['lo']<2**32 and 0<=row['hi']<2**32 and (row['tagged'] or row['lo']==row['hi']==0)
              and 0<row['blocks']<=summary['measured'] and 0<=row['entries']<=24*row['blocks'] and
              all(0<=row[k]<=row['entries'] for k in ('fresh','code','edge','ms')) and
              0<=row['peak10']<=65535 and (row['entries'] or not row['peak10']),'invalid signal summary')
        states=[gain[k] for k in ('normal','high','low','other')]
        check(0<=gain['valid']<=row['blocks'] and -2**31<=gain['min']<=gain['max']<0x7fffffff and
              (gain['valid'] or gain['min']==gain['max']==0) and min(states)>=0 and
              sum(states)<=row['blocks'],'invalid signal gain report')
        mask=row['lo']|(row['hi']<<32)
        key=(row['sys'],row['tagged'],mask)
        check(key not in keys,'duplicate receiver channel')
        keys.add(key)
        found.append(dict(**row,system_name=NAMES[row['sys']-1],mask=mask,
              names=[name for flag,name in names.items() if mask&flag],unknown_mask=mask&~sum(names),
              gain=gain,saturation_status_absent=row['blocks']-sum(states),
              hal_agc_db_range=[-gain['max']/100,-gain['min']/100] if gain['valid'] else None))
    check(sum(x['blocks'] for x in found)==summary['measured'] and
          {x['sys'] for x in found}=={x['system'] for x in systems},'signal inventory mismatch')
    for s in systems:
        group=[x for x in found if x['sys']==s['system']]
        valid=[x['gain'] for x in group if x['gain']['valid']]
        check(all(sum(x[k] for x in group)==s[k] for k in ('entries','fresh','code','edge','ms')) and
              max(x['peak10'] for x in group)==s['peak10'] and
              sum(x['valid'] for x in valid)==s['bp_valid'] and
              min((x['min'] for x in valid),default=0)==s['bp_lo'] and
              max((x['max'] for x in valid),default=0)==s['bp_hi'],'channel totals differ from constellation')
    return dict(source=loc_reference.REV,groups=found,aggregates_checked=True,
                scope='Firmware signal labels and gain reports. A measurement block alone does not establish reception.')
