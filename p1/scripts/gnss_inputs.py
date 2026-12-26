"""QMI LOC v02 on the existing Raphael WLAN QRTR bus. RAM diagnostics only."""
import re
from snapshot import check
from pack_ram import S
import modem_refs as ref

def verify(mode=1):
    api=ref.source('data/qmi-service-loc.json')
    flags=ref.source('src/libqmi-glib/qmi-flags64-loc.h')
    types=ref.source('src/libqmi-glib/qmi-enums-loc.h')
    for name,code in [('Register Events',33),('Start',34),('Stop',35),('Position Report',36),
                      ('GNSS Sv Info',37),('Engine State',43),('NMEA',38),('Inject UTC Time',56),('Set Operation Mode',74),('Get Operation Mode',75),('Get Engine Lock',59)]:
        check(re.search(r'"name"\s*:\s*"'+name+r'"[^}]*?"id"\s*:\s*"0x%04X"'%code,api),'different LOC message '+name)
    for name,num,kind in [('Event Registration Mask',1,'guint64'),('Session ID',1,'guint8'),
        ('Fix Recurrence Type',16,'guint32'),('Intermediate Report State',18,'guint32'),
        ('Minimum Interval between Position Reports',19,'guint32'),('Latitude',16,'gdouble'),
        ('Longitude',17,'gdouble'),('Horizontal Uncertainty Circular',18,'gfloat'),('Session Status',1,'guint32'),
        ('Technology Used',35,'guint32'),('UTC Timestamp',37,'guint64'),('Satellites Used',44,'array')]:
        check(re.search('"'+name+r'"[^}]*?"id"\s*:\s*"0x%02X"[^}]*?"format"\s*:\s*"%s"'%(num,kind),api),'LOC TLV '+name)
    for name,num in [('POSITION_REPORT',0),('GNSS_SATELLITE_INFO',1),('ENGINE_STATE',7),('NMEA',2)]:
        check(re.search('QMI_LOC_EVENT_REGISTRATION_FLAG_'+name+r'\s*=\s*1 <<\s*%d,'%num,flags),'LOC events')
    check('QMI_LOC_SATELLITE_STATUS_TRACKING' in types and 'QMI_LOC_TECHNOLOGY_USED_SATELLITE' in types,'LOC types')
    kernel=(S/'build/artifacts/kernel.macho').read_bytes()
    check(all(x in kernel for x in (b'P1loc: selected=',b'P1loc: peer=',b'P1loc: done=',b'p1_gnss',
          b'P1service: streaming=',b'Raphael ambient light and proximity state')),'missing LOC or light service')
    if b'P1loc: searched=' in kernel:
        import loc_reference
        loc_reference.verify()
    if mode==8:
        import loc_reference,loc_vendor
        loc_reference.verify_measurement();loc_vendor.verify();loc_vendor.origins()
        if b'P1loc: power_status=' in kernel:loc_reference.verify_lpm()
        if b'P1loc: map_bytes=' in kernel:loc_reference.verify_inventory()
        if b'P1loc: bands=' in kernel:loc_reference.verify_channels()
        check(all(k in kernel for k in (b'P1loc: standalone=',b'P1loc: measured=',b'p1_meas',
            b'P1loc: xtra_plan=',b'P1loc: vendor_hosts=')) and
            re.search(r'QMI_LOC_OPERATION_MODE_STANDALONE\s*= 4,',types),'missing passive LOC support')
    if mode in (2,3,4,5,6,7):
        import slpi_inputs as sl
        from board import cells
        check(b'P1loc: standalone=' in kernel and re.search(r'QMI_LOC_OPERATION_MODE_STANDALONE\s*= 4,',types),
              'wrong standalone protocol')
        dt=sl.board.tree()
        h=dt['/soc/qcom,spmi@c440000/qcom,pm8150b@3/qcom,haptics@c000']
        l=dt['/soc/qcom,spmi@c440000/qcom,pm8150l@5/qcom,leds@d300']
        check(h['compatible']==b'qcom,haptics\0' and h['qcom,actuator-type']==b'erm\0' and
              cells(h['reg'])==[0xc000,256] and cells(h['qcom,vmax-mv'])==[3000] and cells(h['qcom,play-rate-us'])==[6667]
              and l['compatible']==b'qcom,qpnp-flash-led-v2\0' and l['status']==b'okay\0' and cells(l['reg'])==[0xd300,256]
              and all(v in kernel for v in (b'raphael-haptic: arbiter=',b'torch: the module says type')),
              'wrong Raphael haptic or torch profile')
    if mode==4:
        check(all(m in kernel for m in (b'P1erm: trial=',b'P1erm: id=',b'P1erm: complete=')),
              'missing on-device IMU measurements')
    if mode in (6,7):
        import board_refs
        driver=board_refs.source('drivers/input/misc/qti-haptics.c').read_text()
        wf=dt['/soc/qcom,spmi@c440000/qcom,pm8150b@3/qcom,haptics@c000/wf_0']
        check(cells(wf['qcom,effect-id'])==[0] and cells(wf['qcom,wf-vmax-mv'])==[3000] and
              cells(wf['qcom,wf-play-rate-us'])==[6667] and wf['qcom,wf-pattern']==b'\x3e'*3 and
              wf['qcom,wf-brake-pattern']==b'\1\0\0\0' and 'qcom,lra-auto-resonance-disable' in wf and
              re.search(r'#define HAP_VMAX_MV_LSB\s+116\b',driver) and
              re.search(r'#define HAP_PLAY_RATE_US_LSB\s+5\b',driver) and
              all(m in kernel for m in (b'P1buzz: armed=',b'P1buzz: complete=')) and
              b'oem p1buzz' in (S/'build/artifacts/loader.efi').read_bytes(),'USB ERM source or DT mismatch')
    if mode==7:
        from store_root import U
        import loc_reference
        loc_reference.verify_measurement()
        if b'P1loc: origin=' in kernel:
            import loc_vendor
            loc_vendor.verify()
            if b'P1loc: vendor_hosts=' in kernel:loc_vendor.origins()
        check(all(k in kernel for k in (b'P1act: ready=',b'P1loc: measured=',b'p1_meas')) and
              b'P1core: capable=' in (U/'root-device/bin/av-playback').read_bytes(),'missing measurement workload')
    if mode==5:
        check(all(m in kernel for m in (b'P1feel: armed=',b'P1feel: released=',b'P1feel: played=')),
              'missing one-shot ERM trigger')
    if mode in (3,4,5,6,7):
        import json
        from snapshot import ROOT
        prior=json.loads((ROOT/'evidence/p1/gnss-device-197.json').read_bytes())
        probe=prior['peripherals']
        check(prior['kernel_sha256']=='24654c781cabccf774245532a9236d39114180bd0c201ec5da11576da00bd643'
              and probe['erm_type_readback'] and probe['torch_type_readback'] and probe['thermal_stage_zero']
              and all(m in kernel for m in (b'P1loc: searched=',b'bounded 60ms test completed',b'hakios-torch')),
              'unverified peripheral services')
        for i in (0,1):
            torch=dt['/soc/qcom,spmi@c440000/qcom,pm8150l@5/qcom,leds@d300/qcom,torch_%d'%i]
            check(torch['label']==b'torch\0' and cells(torch['qcom,id'])==[i] and cells(torch['qcom,current-ma'])==[300]
                  and cells(torch['qcom,max-current'])==[500],'different torch settings')
    return dict(libqmi=ref.REV,loc={k:v for k,v in ref.FILES.items() if 'loc.' in k},rtc_requested=mode in (2,3,4,5,6,7,8),network_assistance=False,wan=False)

def profile(args):
    if any(x.startswith('p1_xtra') for x in args):
        check('p1_xtra=1' in args and 'p1_meas=1' in args and
              len([x for x in args if x.startswith('p1_xtra')])==1,'unverified orbit profile')
    requested={s for s in args if s.startswith(('p1_gnss=','p1_meas','haptic','torch'))}
    quit_flags=[s for s in args if s.startswith('p1_quit')]
    m1=[s for s in args if s.startswith('p1_m1')]
    if m1:check(m1==['p1_m1=1'] and quit_flags==['p1_quit=2'],'M1 only with deferred RAM GPU stop')
    if quit_flags:
        check(quit_flags in (['p1_quit=1'],['p1_quit=2']) and requested=={'p1_gnss=2','p1_meas=1'} and
              'p1_xtra=1' in args,'orderly diagnostic stop reserved for passive LOC')
    if requested=={'p1_gnss=2','p1_meas=1'}:check('p1_xtra=1' in args,'passive LOC needs source-verified orbits')
    check(requested in ({'p1_gnss=2','p1_meas=1'},{'p1_gnss=1'},{'p1_gnss=2','haptic=1','torch=1'},
                         {'p1_gnss=2','haptic=4','torch=3','torch_max_s=5'},
                         {'p1_gnss=2','haptic=6','torch=3','torch_max_s=5'},
                         {'p1_gnss=2','haptic=7','torch=3','torch_max_s=5'},
                         {'p1_gnss=2','haptic=8','torch=3','torch_max_s=5'},
                         {'p1_gnss=2','p1_meas=1','haptic=9','torch=3','torch_max_s=5'}),'unverified LOC joint profile')
    check({'p1_slpi=10','ufs=2','ufs_write=0','modem=0','p1_rmtfs=1','ipa_preboot=2','wifi=1'}<=set(args)
          and len({x.split('=',1)[0] for x in args})==len(args) and
          not any(x.startswith(('p1_bus','p1_rf','p1_wan','raphael_native_bb','var_hfs','ufs_native','loader_return')) for x in args),
          'GNSS allowed only on the low-power diagnostic path')

if __name__=='__main__':print(verify())
