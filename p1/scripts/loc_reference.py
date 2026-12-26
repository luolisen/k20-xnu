"""Qualcomm's public LOC v02 IDL and enum source, bound to Git blobs."""
import hashlib,subprocess,re
from snapshot import ROOT,check
from pack_ram import P
from store_recovery import write_json
REV='aa950a783a4b8fbb41807bab4d840d44643878a9'
HAL_REV='cecac263bde2574fa5376782d2d7e056fea8cf42'
HAL_BLOB='709447cd1ef2ac1179442f9d1f7367c7dc3bb4a5'
BASE='loc_api/loc_api_v02/'
FILES={'location_service_v02.h':'370128c310f7913a4b96d1288a364d7452628b9f',
       'location_service_v02.c':'be8b57d332194088263325751489eead4c2831ac',
       'LocApiV02.cpp':'5b102664e60a0488ca080b5b506baffa02764ccc'}
def source(name):
    f=P/'src/qcom-loc-ref'/REV/BASE/name
    check(name in FILES and f.resolve()==f,'invalid Qualcomm source')
    if f.is_file():raw=f.read_bytes()
    else:
        raw=subprocess.check_output(['curl','-fsSL','--max-time','110','--retry','2',
            'https://raw.githubusercontent.com/qualcomm-linux/location-apis-qcom/'+REV+'/'+BASE+name])
    check(hashlib.sha1(b'blob %d\0'%len(raw)+raw).hexdigest()==FILES[name],'different IDL '+name)
    if not f.exists():
        f.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        with f.open('xb') as out:out.write(raw)
    return raw.decode('utf8')
def verify():
    h,c,api=map(source,FILES)
    values={'ACCURACY_HIGH':3,'SV_STATUS_IDLE':1,'SV_STATUS_SEARCH':2,'SV_STATUS_TRACK':3,'SESS_STATUS_SUCCESS':0,
        'SESS_STATUS_IN_PROGRESS':1,'SESS_STATUS_TIMEOUT':3,'OPER_MODE_STANDALONE':4,'LOCK_NONE':1,
        'ENGINE_STATE_ON':1,'RECURRENCE_PERIODIC':1,'INTERMEDIATE_REPORTS_ON':1}
    for key,n in values.items():check(re.search(r'eQMI_LOC_'+key+r'_V02\s*=\s*'+str(n)+',',h),'LOC enum '+key)
    for key,n in [('SV_INFO_LIST_MAX_SIZE',80),('EXPANDED_SV_INFO_LIST_MAX_SIZE',176),
        ('NMEA_STRING_MAX_LENGTH',200),('EXPANDED_NMEA_STRING_MAX_LENGTH',4095)]:
        check('#define QMI_LOC_'+key+'_V02 '+str(n)+'\n' in h,'LOC limit '+key)
    for field,tag in [('horizontalAccuracyLevel',17),('expandedNmea',16),('expandedSvList',17),('expandedGnssSvUsedList',54)]:
        check(re.search(field+r'_valid\)\),\s+0x%02X,'%tag,c,re.I),'LOC extension '+field)
    check('nmea_report_ptr->expandedNmea_valid' in api and 'qmiLocExpandedSvInfoStructT_v02, gloFrequency' in c,'LOC layout')
    return dict(source='qualcomm-linux/location-apis-qcom',revision=REV,path=BASE,blobs=FILES,enums=values)
def verify_measurement():
    h,c=source('location_service_v02.h'),source('location_service_v02.c')
    check(re.search(r'#define QMI_LOC_SET_GNSS_CONSTELL_REPORT_CONFIG_V02\s+0x0088\b',h) and
          re.search(r'measReportConfig_valid\)\),\s+0x10,\s+QMI_IDL_GENERIC_8_BYTE',c) and
          re.search(r'QMI_IDL_TLV_FLAGS_LAST_TLV \| 0x01,\s+QMI_IDL_GENERIC_4_BYTE,\s+QMI_IDL_OFFSET8\(qmiLocSetGNSSConstRepConfigIndMsgT_v02, status\)',c),
          'different measurement subscription')
    for i,name in enumerate(('GPS','GLO','BDS','GAL','QZSS')):
        check(re.search(r'#define eQMI_SYSTEM_'+name+r'_V02 [^\n]*0x%02xull'% (1<<i),h,re.I),'constellation '+name)
    for key,token in [('EVENT_MASK_GNSS_MEASUREMENT_REPORT','0x01000000ull'),
            ('EVENT_GNSS_MEASUREMENT_REPORT_IND','0x0086'),('SV_MEAS_LIST_MAX_SIZE','16'),
            ('MASK_MEAS_STATUS_GNSS_FRESH_MEAS_VALID','0x08000000ull')]:
        check(re.search(r'#define QMI_LOC_'+key+r'_V02 [^\n]*\b'+token+r'\b',h),'LOC measurement '+key)
    for tag,name in [(0x10,'rcvrClockFrequencyInfo'),(0x1b,'svMeasurement'),(0x1f,'jammerIndicator'),(0x2e,'extSvMeasurement')]:
        check(re.search(r'MeasInfoIndMsgT_v02, '+name+r'_valid\)\),\s+0x%02X,'%tag,c,re.I),'missing measurement field')
    check('#define QMI_LOC_EXT_SV_MEAS_LIST_MAX_SIZE_V02 8\n' in h and
          'qmiLocSVMeasurementStructT_v02 extSvMeasurement[QMI_LOC_EXT_SV_MEAS_LIST_MAX_SIZE_V02]' in h and
          'Default -- 255*1000 ms' in h and 'Range -- 1000 - 255*1000 ms' in h,'LOC measurement extension or timeout')
    for key,value in [('SVINFO_MASK_HAS_EPHEMERIS',1),('SVINFO_MASK_HAS_ALMANAC',2),
            ('SV_INFO_MASK_VALID_SVINFO_MASK',16),('MASK_MEAS_STATUS_SM_VALID',1),
            ('MASK_MEAS_STATUS_MS_VALID',4),('MASK_MEAS_STATUS_BE_CONFIRM',8)]:
        check(re.search(r'#define QMI_LOC_'+key+r'_V02 [^\n]*0x0*%x(?:ull)?\)'%value,h,re.I),'LOC indication '+key)
    def layout(kind,known):
        pattern=r'QMI_IDL_(GENERIC_([1248])_BYTE|AGGREGATE),\s+QMI_IDL_OFFSET8\(qmiLoc'+kind+r'StructT_v02, (\w+)\),'
        offset=0;fields={}
        for form,width,name in re.findall(pattern,c):
            fields[name]=offset
            offset+=int(width) if width else known[name]
        return offset,fields
    size,_=layout('SVTimeSpeed',{})
    check(layout('SvInfo',{})==(28,dict(validMask=0,system=4,gnssSvId=8,healthStatus=10,svStatus=11,
            svInfoMask=15,elevation=16,azimuth=20,snr=24)) and
          layout('JammerIndicator',{})==(8,dict(agcMetricDb=0,bpMetricDb=4)),'LOC observation layout')
    span,cols=layout('SVMeasurement',{'svTimeSpeed':size})
    check(size==25 and span==90 and layout('JammerIndicator',{})[0]==8 and
          [cols[k] for k in ('svStatus','validMeasStatusMask','measurementStatus','CNo')]==[3,11,19,27],
          'incompatible measurement IDL')
    return dict(size=span,source=REV)

def verify_rf():
    path='utils/gps_extended_c.h'
    f=P/'src/qcom-loc-ref'/HAL_REV/path
    check(f.resolve()==f,'invalid Qualcomm HAL path')
    raw=f.read_bytes() if f.exists() else subprocess.check_output(['curl','-fsSL','--max-time','70','--retry','2',
        'https://raw.githubusercontent.com/qualcomm-linux/location-hal-qcom/'+HAL_REV+'/'+path])
    check(hashlib.sha1(b'blob %d\0'%len(raw)+raw).hexdigest()==HAL_BLOB and
          b'#define GNSS_INVALID_JAMMER_IND 0x7FFFFFFF\n' in raw,'different jammer sentinel')
    method=source('LocApiV02.cpp').split('bool LocApiV02::convertJammerIndicator(',1)[1].split('\n}',1)[0]
    check(re.search(r'GNSS_INVALID_JAMMER_IND !=\s+gnss_measurement_report_ptr.jammerIndicator.bpMetricDb',method)
          and '-(double)gnss_measurement_report_ptr.jammerIndicator.bpMetricDb / 100.0;' in method,'different AGC conversion')
    if not f.exists():
        f.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        with f.open('xb') as out:out.write(raw)
    return dict(revision=HAL_REV,path=path,blob=HAL_BLOB,invalid=0x7fffffff,conversion_revision=REV)
if __name__=='__main__':
    v=verify()
    write_json(ROOT/'evidence/p1/loc-reference.json',v);print(v['revision'])

def verify_orbits():
    """Read-only capabilities. No server selection follows from a guessed URL."""
    h,c,api=map(source,FILES)
    for msg,number in [('GET_PREDICTED_ORBITS_DATA_SOURCE',54),('GET_PREDICTED_ORBITS_DATA_VALIDITY',55),('GET_CONSTELLATION_CONTROL',191)]:
        for suffix in ('REQ','RESP','IND'):
            check(re.search(r'#define QMI_LOC_'+msg+'_'+suffix+r'_V02\s+0x%04x\b'%number,h,re.I),'unexpected LOC query')
    for name,tag in [('allowedSizes',16),('serverList',17),('validityInfo',16)]:
        check(re.search(r'qmiLocGetPredictedOrbitsData(?:Source|Validity)IndMsgT_v02, '+name+
            r'_valid\)\),\s+0x%02X,\s+QMI_IDL_AGGREGATE'%tag,c),'unexpected orbits response')
    for i,name in enumerate(('gps','glonass','bds','qzss','galileo','navic')):
        check(re.search(r'qmiLocGetConstellationConfigIndMsgT_v02, '+name+
                  r'_status_valid\)\),\s+0x%02X,\s+QMI_IDL_GENERIC_4_BYTE'%(16+i),c),'constellation order')
    for key,value in [('ENABLED_MANDATORY',0),('ENABLED_INTERNALLY',1),('ENABLED_BY_CLIENT',2),
              ('DISABLED_NOT_SUPPORTED',100),('DISABLED_INTERNALLY',101),('DISABLED_BY_CLIENT',102),
              ('DISABLED_NO_MEMORY',103)]:
        check(re.search('eQMI_LOC_CONSTELLATION_'+key+r'_V02\s*=\s*'+str(value)+r',',h),'constellation state '+key)
    check('#define QMI_LOC_MAX_SERVER_ADDR_LENGTH_V02 255\n' in h and
          '#define QMI_LOC_MAX_PREDICTED_ORBITS_SERVERS_V02 3\n' in h and
          'uint64_t startTimeInUTC;' in h and 'uint16_t durationHours;' in h and
          'uint32_t maxFileSizeInBytes;' in h and 'uint32_t maxPartSize;' in h and
          'QMI_LOC_GET_CONSTELLATION_CONTROL_REQ_V02' in api,'orbit metadata mismatch')
    return dict(revision=REV,requests=[54,55,191])

def verify_xtra():
    """The current XTRA request is 0xa7. The older 0x35 is deprecated."""
    h,c=source('location_service_v02.h'),source('location_service_v02.c')
    for suffix in ('REQ','RESP','IND'):
        check(re.search(r'#define QMI_LOC_INJECT_XTRA_DATA_'+suffix+r'_V02\s+0x00A7\b',h),'LOC XTRA number')
    check('#define QMI_LOC_MAX_XTRA_PART_LEN_V02 1024\n' in h and
          'Number of the current XTRA data part; starts at 1.' in h and
          'eQMI_LOC_XTRA_DATA_V02 = 0,' in h,'XTRA sizes and numbering')
    for section,fields in [('Req',[(1,'totalSize',4),(2,'totalParts',2),(3,'partNum',2)]),
                           ('Ind',[(1,'status',4),(16,'partNum',2),(17,'ConstellationMask',8)])]:
        name='qmiLocInjectXtraData'+section+'MsgT'
        raw=c.split(' '+name+'_data_v02[] = {',1)[1].split('};',1)[0]
        for tag,key,width in fields:
            check(re.search(r'0x%02X,\s+QMI_IDL_GENERIC_%d_BYTE,\s+QMI_IDL_OFFSET8\(%s_v02, %s\)'%
                            (tag,width,name,key),raw),'XTRA field '+key)
        if section=='Req':
            check(re.search(r'0x04,\s+QMI_IDL_FLAGS_IS_ARRAY \| QMI_IDL_FLAGS_IS_VARIABLE_LEN \| '
                  r'QMI_IDL_FLAGS_SZ_IS_16 \|\s+QMI_IDL_GENERIC_1_BYTE,\s+QMI_IDL_OFFSET8\(qmiLocInjectXtraDataReqMsgT_v02, partData\)',raw),
                  'different XTRA wire length')
    return dict(revision=REV,request=167,chunk=1024,first_part=1)

COMMON_REV='9cd3155405e5985e8e06071c998ed1c650fdde60'
COMMON_FILES={'include/common_v01.h':'de9b056c5a4027cfcd85c4665f7923c1b1219a6b',
              'common/common_v01.c':'503642d358aa350de081d9997e82a9f5a588b676'}

def common(name):
    f=P/'src/qcom-loc-ref'/COMMON_REV/name
    check(name in COMMON_FILES and f.resolve()==f,'invalid QMI reference')
    raw=f.read_bytes() if f.exists() else subprocess.check_output(
        ['curl','-fsSL','--max-time','60','--retry','2',
         'https://raw.githubusercontent.com/qualcomm/qmi-framework/'+COMMON_REV+'/'+name])
    check(hashlib.sha1(b'blob %d\0'%len(raw)+raw).hexdigest()==COMMON_FILES[name],
          'different QMI reference '+name)
    if not f.exists():
        f.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        with f.open('xb') as out:out.write(raw)
    return raw.decode()

def verify_inventory():
    h=source('location_service_v02.h');c=source('location_service_v02.c')
    a=common('include/common_v01.h');b=common('common/common_v01.c')
    check(re.search(r'QMI_GET_SUPPORTED_MESSAGES_ARRAY_MAX_V01\s+8192\b',a) and
          'bit 0 represents message ID 0' in a and 'QMI_ERR_GENERAL_V01 = 0x002E,' in a and
          re.search(r'0x10,\s+QMI_IDL_FLAGS_IS_ARRAY \| QMI_IDL_FLAGS_IS_VARIABLE_LEN \| '
                    r'QMI_IDL_FLAGS_SZ_IS_16 \|\s+QMI_IDL_GENERIC_1_BYTE,\s+'
                    r'QMI_IDL_OFFSET8\(qmi_get_supported_msgs_resp_v01, supported_msgs\)',b),
          'unexpected QMI supported message format')
    for name,code,ids in [('SUPPORTED_MSGS',30,('REQ','RESP')),('FIX_CRITERIA',51,('REQ','RESP','IND'))]:
        check(all(re.search(r'^#define QMI_LOC_GET_'+name+'_'+k+r'_V02\s+0x%04X$'%code,h,re.M)
                  for k in ids),'unexpected v02 query '+name)
    data=c.split('static const uint8_t qmiLocGetFixCriteriaIndMsgT_data_v02[] = {')[1].split('};')[0]
    check('qmiLocGetFixCriteriaReqMsgT is empty' in c and
          re.findall(r'0x(\w+),\s+QMI_IDL_GENERIC_4_BYTE,\s+QMI_IDL_OFFSET8\(qmiLocGetFixCriteriaIndMsgT_v02, (\w+)\)',data)
          ==[('01','status'),('10','horizontalAccuracyLevel'),('11','intermediateReportState'),
             ('12','minInterval'),('14','configAltitudeAssumed'),('15','minIntermediatePositionReportInterval'),
             ('16','positionReportTimeout')] and
          re.search(r'0x18,\s+QMI_IDL_AGGREGATE,\s+QMI_IDL_OFFSET8\(qmiLocGetFixCriteriaIndMsgT_v02, powerMode\),'
                    r'\s+QMI_IDL_TYPE88\(0, 1\)',data),'unexpected fix criteria response')
    return dict(location_revision=REV,common_revision=COMMON_REV,query=30,criteria=51,power=65,
                map_byte_order='LSB first',ack_error_general=46)

def verify_lpm():
    """Check the GET transaction alone against the pinned v02 IDL."""
    h=source('location_service_v02.h');c=source('location_service_v02.c')
    for suffix in ('REQ','RESP','IND'):
        check(re.search(r'^#define QMI_LOC_GET_LOW_POWER_MODE_'+suffix+r'_V02\s+0x0041$',h,re.M),
              'unexpected GNSS low-power query')
    block=c.split('static const uint8_t qmiLocGetLowPowerModeIndMsgT_data_v02[] = {',1)
    check('qmiLocGetLowPowerModeReqMsgT is empty' in c and len(block)==2,'unexpected query body')
    fields=block[1].split('};',1)[0]
    check(re.findall(r'(0x\w+),\s+QMI_IDL_GENERIC_(\d)_BYTE,\s+QMI_IDL_OFFSET8\(qmiLocGetLowPowerModeIndMsgT_v02, (\w+)\)',fields)
          ==[('0x01','4','status'),('0x10','1','lowPowerMode')] and
          'QMI_IDL_TLV_FLAGS_OPTIONAL' in fields and 'lowPowerMode_valid' in fields,
          'unexpected low-power indication')
    return dict(location_revision=REV,query=65,status_tlv=1,optional_tlv=16,writes=False)

def verify_m1():
    h,c,api=map(source,FILES)
    common_h,common_c=map(common,COMMON_FILES)
    check('QMI_GET_SUPPORTED_FIELDS_ARRAY_MAX_V01 32' in common_h and
          'bit 0 represents field ID 16' in common_h and
          re.search(r'0x01,\s+QMI_IDL_GENERIC_2_BYTE,\s+QMI_IDL_OFFSET8\(qmi_get_supported_fields_req_v01, msg_id\)',common_c)
          and re.search(r'0x10,\s+QMI_IDL_FLAGS_IS_ARRAY \| QMI_IDL_FLAGS_IS_VARIABLE_LEN \|\s+QMI_IDL_GENERIC_1_BYTE,'
                        r'\s+QMI_IDL_OFFSET8\(qmi_get_supported_fields_resp_v01, request_fields\)',common_c),
          'unsupported QMI capability layout')
    check(all(re.search(r'#define QMI_LOC_GET_SUPPORTED_FIELDS_'+k+r'_V02\s+0x001F\b',h)
              for k in ('REQ','RESP')) and 'QMI_LOC_GET_SUPPORTED_FIELDS_REQ_V02, QMI_IDL_TYPE16(1, 2), 5' in c
          and 'QMI_LOC_GET_SUPPORTED_FIELDS_RESP_V02, QMI_IDL_TYPE16(1, 3), 115' in c,
          'different location capability messages')
    check('eQMI_LOC_POWER_MODE_IMPROVED_ACCURACY_V02 = 1,' in h and 'full power mode (non-DPO)' in h and
          re.search(r'case GNSS_POWER_MODE_M1:\s+return eQMI_LOC_POWER_MODE_IMPROVED_ACCURACY_V02;',api)
          and re.search(r'0x1A,\s+QMI_IDL_AGGREGATE,\s+QMI_IDL_OFFSET8\(qmiLocStartReqMsgT_v02, powerMode\),'
                        r'\s+QMI_IDL_TYPE88\(0, 1\)',c)
          and re.findall(r'QMI_IDL_GENERIC_4_BYTE,\s+QMI_IDL_OFFSET8\(qmiLocPowerModeStructT_v02, (\w+)\)',c)
                    ==['powerMode','timeBetweenMeasurement'],'unexpected M1 type')
    return dict(location_revision=REV,common_revision=COMMON_REV,blobs=COMMON_FILES,
                query=31,message=34,option=26,first_optional=16,bit=10,power_mode=1)

def verify_channels():
    """Bind the signal mask, optional saturation enum and their field widths."""
    h=source('location_service_v02.h');c=source('location_service_v02.c')
    for name,tag,width in [('gnssSignalType',30,8),('agcStatus',67,4)]:
        check(re.search(r'MeasInfoIndMsgT_v02, '+name+r'_valid\)\),\s+0x%02X,\s+'%tag+
              r'QMI_IDL_FLAGS_OFFSET_IS_16 \| QMI_IDL_GENERIC_%d_BYTE,\s+'%width+
              r'QMI_IDL_OFFSET16ARRAY\(qmiLocEventGnssSvMeasInfoIndMsgT_v02, '+name+r'\)',c,re.I),
              'different signal information TLV')
    for name,v in [('NO_SATURATION',0),('FRONT_END_GAIN_MAXIMUM_SATURATION',1),('FRONT_END_GAIN_MINIMUM_SATURATION',2)]:
        check(re.search('eQMI_LOC_'+name+r'_V02\s*=\s*'+str(v)+',',h),'different AGC state')
    entries=re.findall(r'^#define QMI_LOC_MASK_GNSS_SIGNAL_TYPE_(\w+)_V02 \(\(qmiLocGnssSignalTypeMaskT_v02\)0x([0-9a-fA-F]+)ull\)',h,re.M)
    values={int(bit,16):label for label,bit in entries}
    check(len(values)==len(entries)==24 and set(values)=={1<<i for i in range(24)}
          and values[1]=='GPS_L1CA' and values[8]=='GPS_L5_Q','unknown signal labels')
    return values
