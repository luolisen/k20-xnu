"""Verify the DMS and NAS protocol descriptions from pinned upstream Git objects."""
import hashlib,re,subprocess
from pack_ram import P
from snapshot import check
REV='1cad48593c8335b9b18992f97bf5320b110a112a'
FILES={
    "src/libqmi-glib/qmi-flags64-loc.h": "915af718f54e71cfd937f18cbcc647941c0642f1",
    "data/qmi-service-loc.json": "b6f079a5489c4b1bf592e7297da410c2543f6210",
    "src/libqmi-glib/qmi-enums-loc.h": "52b279bd55f4598bbfe775e720de3de154424353",
    "data/qmi-service-dms.json": "8c0bf08d1945cb0873701a30f62539380a720924",
    "src/libqmi-glib/qmi-enums-dms.h": "2a9846b0f59f8314a368022ca91bceeb1c4ee6db",
    "data/qmi-service-nas.json": "7c9499b81ae83eda5c873ee8d7a553ba23623efa",
    "src/libqmi-glib/qmi-enums-nas.h": "656aefecd7137fc08792d0795fc92f3d03cb6d15"
}
def source(path):
    f=P/'src/libqmi-ref'/REV/path
    check(path in FILES and f.resolve()==f,'unexpected protocol source')
    if f.exists():raw=f.read_bytes()
    else:
        url='https://raw.githubusercontent.com/linux-mobile-broadband/libqmi/'+REV+'/'+path
        raw=subprocess.check_output(['curl','-fsSL','--max-time','60','--retry','2',url])
    check(hashlib.sha1(('blob %d\0'%len(raw)).encode()+raw).hexdigest()==FILES[path],'libqmi source changed '+path)
    if not f.exists():
        f.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        with f.open('xb') as h:h.write(raw)
    return raw.decode()
def verify():
    svc=source('data/qmi-service-dms.json')
    enums=source('src/libqmi-glib/qmi-enums-dms.h')
    for name,v in [('ONLINE',0),('LOW_POWER',1),('OFFLINE',3),('SHUTTING_DOWN',5),('PERSISTENT_LOW_POWER',6)]:
        check(re.findall(r'^\s*QMI_DMS_OPERATING_MODE_'+name+r'\s*=\s*(\d+),',enums,re.M)==[str(v)],'operating mode '+name)
    for name,num in [('Get Operating Mode','0x002D'),('Set Operating Mode','0x002E')]:
        part=svc.split('"'+name+'"')[1].split('// ***')[0]
        check(re.findall(r'"id"\s*:\s*"(0x[0-9A-F]+)"',part)[:2]==[num,'0x01'] and
              re.search(r'"name"\s*:\s*"Mode"[^}]*"format"\s*:\s*"guint8"[^}]*"QmiDmsOperatingMode"',part),
              'wrong DMS layout '+name)
        if name.startswith('Get'):check(re.search(r'"Hardware Restricted Mode"[^}]*"0x11"[^}]*"guint8"',part),'hardware restriction')
    nas=source('data/qmi-service-nas.json');values=source('src/libqmi-glib/qmi-enums-nas.h')
    check(re.search(r'"Get Serving System"[^}]*"0x0024"',nas) and
          re.search(r'QMI_NAS_REGISTRATION_STATE_REGISTERED\s*=\s*0x01,',values),'NAS registration source')
    serving=nas.split('"Get Serving System"')[1].split('// ***')[0]
    for name,tag in [('Serving System','01'),('Roaming Indicator','10'),('Current PLMN','12')]:
        check(re.search('"'+name+r'"\s*,\s*"id"\s*:\s*"0x'+tag+'"',serving),'NAS field '+name)
    check(re.search(r'"LTE Signal Strength"\s*,\s*"id"\s*:\s*"0x14"',nas) and
          re.search(r'"RSRP"\s*,\s*"format"\s*:\s*"gint16"',nas),'LTE RSRP mandatory type')
    return dict(revision=REV,blobs=FILES)
if __name__=='__main__':print('libqmi protocol references verified',verify()['revision'])
