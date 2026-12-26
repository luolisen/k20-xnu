"""Replay the station's registration, rate lookup and two-band assignment.
No SSID, password, BSSID or packets are obtained from the handset.
"""
import argparse,hashlib,json,os,re,subprocess,tempfile
from pathlib import Path
from snapshot import ROOT,PRIVATE,check
from pack_ram import S,P
from ios_images import digest
from store_recovery import write_json
import wifi_air as air,field_link as link

LX=S/'wifi/lx/src/lx_80211.c'
B=S/'xnu-deps/build/ath10k'
MAC=B/'linux/ath10k/mac.c'
REF=P/'src/board-ref/wifi-7.0.14/net/wireless/core.c'
H=B/'freebsd/sys/compat/linuxkpi/common/include/net'
def method(src,start):
    i=src.index(start)
    return src[i:src.index('\n}',i)+2]+'\n'

def exercise():
    from clean_kernel import wifi_input
    src=LX.read_text()
    mac=MAC.read_text()
    check('sband->band = band;' in REF.read_text() and
        'return (linuxkpi_80211_wiphy_register(wiphy));' in (H/'cfg80211.h').read_text() and
        'error = wiphy_register(hw->wiphy);' in (H/'mac80211.h').read_text() and
        'ratemask = sta->deflink.supp_rates[band];' in mac and 'band = def.chan->band;' in mac,
        'driver or registration path changed')
    check('sta->deflink.supp_rates[band->band] = rates;' in src,'unexpected station rate assignment')
    rates=list(map(int,re.findall(r'\.bitrate = (\d+)',mac.split('struct ieee80211_rate ath10k_rates[] = {')[1].split('};')[0])))
    first=int(re.search(r'#define ATH10K_MAC_FIRST_OFDM_RATE_IDX (\d+)',mac)[1])
    check(len(rates)==12 and first==4 and 'ath10k_a_rates (ath10k_rates + ATH10K_MAC_FIRST_OFDM_RATE_IDX)' in mac,
          'ath10k rates changed')
    def data(b):return ','.join('{'+str(x)+'}' for x in b)
    # The vectors use Linux's rate table, with basic and non-basic rates.
    harness="""
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <assert.h>
#include <stdio.h>
#define NUM_NL80211_BANDS 6
struct rate { unsigned bitrate; };
struct ieee80211_supported_band { int n_bitrates; unsigned band; struct rate *bitrates; };
struct wiphy { struct ieee80211_supported_band *bands[NUM_NL80211_BANDS]; };
struct station { struct { uint32_t supp_rates[NUM_NL80211_BANDS]; } deflink; };
static struct rate hw_rates[]={@RATES@};
""".replace('@RATES@',data(rates))
    harness+=method(src,'int\nlinuxkpi_80211_wiphy_register(')+method(src,'static uint32_t\nrates_of(')
    harness+="""
static void put(struct station *sta, struct ieee80211_supported_band *band, uint32_t rates) {
    @PUT@
}
int main(void) {
    struct ieee80211_supported_band a={12,0,hw_rates},b={8,0,hw_rates+4};
    struct wiphy w={.bands={&a,&b,NULL,NULL,NULL,NULL}};
    struct station sta={0};
    put(&sta,&b,255);
    assert(sta.deflink.supp_rates[1]==0 && sta.deflink.supp_rates[0]==255);
    assert(linuxkpi_80211_wiphy_register(&w)==0);
    assert(linuxkpi_80211_wiphy_register(&w)==0 && a.band==0 && b.band==1);
    unsigned cases=0;
    for (unsigned k=0;k<2;++k) {
        struct ieee80211_supported_band *s=w.bands[k];
        for (unsigned mask=0;mask<(1u<<s->n_bitrates);++mask) {
            uint8_t in[16]={0}; unsigned n=0; uint32_t basic=0;
            for (int j=0;j<s->n_bitrates;++j) if (mask & (1u<<j))
                in[n++]=s->bitrates[j].bitrate/5 | ((1u<<j)&0x555 ? 128 : 0);
            in[n++]=127;
            uint32_t v=rates_of(s,in,n,&basic);
            assert(v==mask && basic==(mask&0x555u));
            sta.deflink.supp_rates[1-k]=0x80000000;
            put(&sta,s,v);
            assert(sta.deflink.supp_rates[k]==mask && sta.deflink.supp_rates[1-k]==0x80000000);
            ++cases;
        }
    }
    printf("%u\\n",cases);
}
""".replace('@PUT@',re.search(r'sta->deflink.supp_rates\[band->band\] = rates;',src)[0])
    with tempfile.TemporaryDirectory() as work:
        c=Path(work)/'band.c';exe=c.with_suffix('')
        c.write_text(harness)
        subprocess.run(['clang','-std=c11','-Werror','-Wall','-Wextra','-O1','-fsanitize=address,undefined',
                '-fno-sanitize-recover=all',c,'-o',exe],check=True)
        cases=int(subprocess.check_output([exe]))
    check(cases==4352,'wrong rate coverage')
    return dict(cases=cases,synthetic=True,bands_ghz=[2.4,5],old_5ghz_zero_index_reproduced=True,
        asan=True,ubsan=True,source_sha256={p.name:digest(p) for p in (REF,MAC,LX,H/'mac80211.h',H/'cfg80211.h')},
        objects={str(k):digest(wifi_input(k)) for k in (91,96,99)})

TARGET=re.compile(r'^lx: the network that is wanted: an access point on channel (\d+) \((\d+) MHz\) at (-?\d+) dBm,',re.M)
WIDTH=re.compile(r'^lx: the channel is taken, (\d+) MHz wide around (\d+) MHz: 0$',re.M)
RATES=re.compile(r'^lx: the driver is told of the association \(rates (0x[0-9a-f]+|0), HT (yes|no), VHT (yes|no), (\d+) streams\)$',re.M)
SUITE=re.compile(r'^P1rsn: group=(\d+) pair_ccmp=([01]) psk=([01]) sae=([01])$',re.M)

def suites(t):
    """Capabilities of the requested target only. No raw discovery data."""
    rows=[];last=0
    for attempt,m in enumerate(link.JOIN.finditer(t)):
        b=t[last:m.start()];last=m.end()
        matches=list(SUITE.finditer(b))
        check(len(matches)<=1 and b.count('P1rsn:')==len(matches),'invalid selected capability history')
        if not matches:continue
        g,p,k,s=map(int,matches[0].groups())
        targets=list(TARGET.finditer(b))
        check(len(targets)==1 and matches[0].end()<targets[0].start() and 0<=g<=255,
            'invalid selected capability context')
        rows.append(dict(attempt=attempt,group_suite_type=g,pairwise_ccmp=bool(p),
                offers_psk=bool(k),offers_sae=bool(s),status=int(m[1])))
    return rows

def rejected(t):
    """Attach a failure stage only to a complete, ordered attempt."""
    last=0;out=[];known={r['attempt']:r for r in suites(t)}
    for attempt,m in enumerate(link.JOIN.finditer(t)):
        b=t[last:m.start()];last=m.end()
        if not int(m[1]):continue
        row=dict(attempt=attempt,status=int(m[1]))
        targets=list(TARGET.finditer(b))
        if len(targets)==1:
            found=targets[0]
            ch,mhz,dbm=map(int,found.groups())
            line=b[found.start():].split('\n',1)[0]
            row.update(channel=ch,frequency_mhz=mhz,initial_dbm=dbm)
            if 'IT CANNOT BE JOINED: it ciphers frames to everybody with something other than CCMP' in line:
                group=known.get(attempt,{}).get('group_suite_type')
                check(group!=4,'group suite conflicts with rejection')
                row.update(reason='unsupported_group_cipher',group_suite_type=group,before_handshake=True)
            timeout='lx: AUTHENTICATION: NO ANSWER from the access point to three requests (status 0)\n'
            if timeout in b and line.endswith('; WPA2 PSK and CCMP'):
                widths=list(WIDTH.finditer(b))
                check(len(widths)==1 and found.end()<widths[0].start()<b.index(timeout) and
                      b.count('lx: AUTHENTICATION:')==1 and 'lx: ASSOCIATION:' not in b and
                      int(m[1])==60,'ambiguous authentication timeout')
                width,center=map(int,widths[0].groups())
                check(width in (20,40,80) and abs(center-mhz) in {20:(0,),40:(10,),80:(10,30)}[width],
                      'unexpected primary/center frequency')
                row.update(reason='open_system_auth_timeout',width_mhz=width,center_mhz=center,
                           before_handshake=True,tx_on_air_verified=False)
        out.append(row)
    return out

def describe(t):
    # Only pair an accepted association with the target of the same attempt.
    last=0;result=[]
    for m in link.JOIN.finditer(t):
        b=t[last:m.start()];last=m.end()
        if int(m[1]):continue
        targets=TARGET.findall(b);width=WIDTH.findall(b);rates=RATES.findall(b)
        check(len(targets)==len(width)==len(rates)==1 and b.count('lx: THE NETWORK IS JOINED: frames can pass')==1,
            'unmatched target, width, capabilities or completion')
        ch,mhz,dbm=map(int,targets[0]);size,center=map(int,width[0]);mask,ht,vht,nss=rates[0]
        check((2400<=mhz<=2500 or 4900<=mhz<5925) and size in (20,40,80) and abs(center-mhz)<=size//2 and
              -128<dbm<0 and ch>0 and 1<=int(nss)<=2,'unexpected channel or capability')
        result.append(dict(channel=ch,frequency_mhz=mhz,initial_dbm=dbm,width_mhz=size,
            center_mhz=center,legacy_rate_mask=int(mask,0),ht=ht=='yes',vht=vht=='yes',rx_streams=int(nss)))
    return result

def pauses(t):
    """Adjacent up samples with positive TX acknowledgments but zero unicast growth.
    Report whether there was explicit outbound DNS or HTTPS establishment demand.
    No inference from idle intervals or across a link boundary.
    """
    snapshots=air.snapshots(t)
    joins=list(link.CHANGE.finditer(t))
    out=[]
    for j,up in enumerate(joins):
        if int(up[1])!=1:continue
        end=joins[j+1].start() if j+1<len(joins) else len(t)
        rows=[s for s in snapshots if up.end()<s[0] and s[1]<end and s[2]]
        spans=[]
        i=0
        while i+1<len(rows):
            z=i
            while z+1<len(rows) and rows[z+1][3]['in_unicast']==rows[i][3]['in_unicast']:z+=1
            if z>i:
                d=air.delta(rows[i][3],rows[z][3])
                if d['ack']>0 and d['out_dns_udp']+d['out_tcp443_syn']>0:
                    spans.append(dict(start=i,end=z,ack=d['ack'],incoming_group=d['in_group'],
                        outgoing_dns=d['out_dns_udp'],outgoing_syn=d['out_tcp443_syn'],
                        later_unicast=z+1<len(rows),scans=t.count('K20/P1 WLAN scan status=',rows[i][1],rows[z][0])))
            i=max(i+1,z)
        out.append(spans)
    return out

def report(n):
    # wifi_air.report verifies the exact audio APFS and boot arguments.
    # The independent video charts may still be running when association
    # fails. Only stream_device.report can validate their completion.
    radio=air.report(n);obs=PRIVATE/'observations'/str(n)/'log'
    live=link.reads(obs,PRIVATE/'runs'/radio['run'])
    t,c=link.continuous(live)
    check(c==radio['coverage'],'history changed')
    join=describe(t);flat=pauses(t)
    check(len(join)==len(flat)==len(radio['associations']),'link count mismatch')
    for info,samples,window in zip(join,flat,radio['associations']):
        info.update(unicast_plateaus=samples,snapshots=window['snapshots'],firmware_down=window['firmware_down'],
                    scan_completions=window['scan_completions'],end_status=window['end_status'])
    requests=radio['requests']
    by_site={}
    for site in air.SITES:
        rows=[v for v in requests if v['site']==site]
        by_site[site]=dict(attempts=len(rows),http=sum(v['last_observed']=='http' for v in rows),
            statuses=[v['http'] for v in rows],families=[v['family'] for v in rows],errors=[v['err'] for v in rows])
    r=dict(trial=n,run=radio['run'],coverage=c,kernel_sha256=radio['kernel_sha256'],root_sha256=radio['root_sha256'],
        joins=join,rejected=rejected(t),selected_capabilities=suites(t),
        station_results=[int(m[1]) for m in link.JOIN.finditer(t)],
        command_results=list(map(int,re.findall(r'^P1join: requested rc=(\d+)$',t,re.M))),
        probe_finished=radio['probe_finished'],attempts=len(requests),http_responses=radio['http_responses'],sites=by_site,
        limits=['Only fully captured intervals are analysed. HTTP errors and redirects count as responses.',
        'This report covers wireless activity. Audio and video require separate completion evidence.',
        'The mask is from the station after association, not measured throughput.',
        'Flat unicast intervals require TX ACK growth and outgoing DNS or SYN. Counts are asynchronous and unmatched.',
        'Use the entire run for endpoint totals. Storefront browsing and purchases are untested.'])
    if 'bin/radio-open' in radio['components']:
        import radio_pages
        r['settings']=radio_pages.analyse(t)
    else:check('P1page:' not in t,'unexpected Settings workload')
    write_json(ROOT/f'evidence/p1/wifi-bands-{n}.json',r)
    return r

if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('trial',nargs='*',type=int)
    nums=ap.parse_args().trial
    if not nums:
        d=exercise()
        write_json(ROOT/'evidence/p1/wifi-bands-host.json',d)
        print(d)
    for n in nums:print(report(n))
