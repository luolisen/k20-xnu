"""Validate read-only PDC messages, subscription scope and live RPMh resources."""
import hashlib, re, subprocess
from snapshot import check,PRIVATE
from pack_ram import P
import board,board_refs,modem_refs
LIB='linux-mobile-broadband/libqmi'
HOT='Sr-0w/hotdog-linux-bringup'
HOT_REV='47087509c4289c2580c54f5433e55366b2e00445'
SOURCES=(
 (LIB,modem_refs.REV,'data/qmi-service-pdc.json','796a5349e089a5e438fbc81a3e98747ee35173ee'),
 (LIB,modem_refs.REV,'src/libqmi-glib/qmi-enums-pdc.h','1e2d4d6a0fdd0d5a2536e01abc9dc4df9cda7f33'),
 (LIB,modem_refs.REV,'src/qmicli/qmicli-pdc.c','4e7a19c4e6448d367422e3fdbb7aa866c34c475e'),
 (HOT,HOT_REV,'aports/temp/libqmi/0001-pdc-add-subscription-id.patch','b6f0f1e782242ae10d462e22d628067085dd6831'),
 (LIB,modem_refs.REV,'src/libqmi-glib/qmi-errors.h','541c04bc5185814b14e7b99e521db5c0f86064c7'))
def source(spec):
    repo,rev,path,sha=spec
    f=P/'src/pdc-ref'/rev/path
    check(spec in SOURCES and f.resolve()==f,'unexpected PDC source')
    if f.exists():raw=f.read_bytes()
    else:
        url=f'https://raw.githubusercontent.com/{repo}/{rev}/{path}'
        raw=subprocess.check_output(['curl','-fsSL','--max-time','60','--retry','2',url])
    check(hashlib.sha1(('blob %d\0'%len(raw)).encode()+raw).hexdigest()==sha,'PDC source changed '+path)
    if not f.exists():
        f.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        with f.open('xb') as h:h.write(raw)
    return raw.decode()
def rails():
    nodes=board.parse((PRIVATE/'pre-p1/live.dtb').read_bytes())
    check(nodes['/']['model']==b'RAPHAEL\0' and board.cells(nodes['/']['qcom,msm-id'])==[339,0x20000],'live DT mismatch')
    doc={}
    for res,leaf,uv,ua in [('ldoa5','pm8150-l5',880000,23800),('ldoc3','pm8150l-l3',1200000,51800)]:
        path='/soc/rpmh-regulator-'+res
        ctl=nodes[path];reg=nodes[path+'/regulator-'+leaf]
        check(ctl['compatible']==b'qcom,rpmh-vrm-regulator\0' and ctl['qcom,resource-name']==res.encode()+b'\0'
              and ctl['qcom,regulator-type']==b'pmic5-ldo\0' and ctl['proxy-supply']==reg['phandle']
              and reg['qcom,proxy-consumer-enable']==b'' and board.cells(reg['qcom,proxy-consumer-current'])==[ua]
              and all(board.cells(reg[k])==[uv] for k in ('regulator-min-microvolt','regulator-max-microvolt','qcom,init-voltage')),
              'unmatched RPMh resource '+res)
        users=sorted(p+'/'+k for p,props in nodes.items() for k,b in props.items() if k.endswith('-supply') and b==reg['phandle'])
        doc[res]=dict(nominal_uv=uv,proxy_ua=ua,init_mode=board.cells(reg['qcom,init-mode'])[0],supplies=users)
    return doc
def verify():
    svc,enums,cli,patch,errors=map(source,SOURCES)
    check(re.findall(r'^\s*QMI_PROTOCOL_ERROR_NOT_PROVISIONED\s*=\s*(\d+),',errors,re.M)==['16'] and
          re.search(r'get_selected_config_output_get_indication_result[\s\S]{1,420}error_code != QMI_PROTOCOL_ERROR_NOT_PROVISIONED',cli)
          and re.search(r'"Indication Result"[^}]*"0x01"[^}]*"guint16"',svc),'PDC result code reference')
    for name,num in [('PLATFORM',0),('SOFTWARE',1)]:
        check(re.findall('QMI_PDC_CONFIGURATION_TYPE_'+name+r'\s*=\s*(\d+),',enums)==[str(num)],'configuration type')
    for name,code in [('Get Selected Config','22'),('List Configs','24'),('Get Config Info','28')]:
        for typ in ('Message','Indication'):
            check(re.search(f'"{name}"'+r'\s*,\s*"type"\s*:\s*"'+typ+r'"[^}]*"id"\s*:\s*"0x'+code+'"',svc),'PDC '+name)
        check('qmi_client_pdc_'+name.lower().replace(' ','_') in cli,'qmicli '+name)
    for name,tag in [('Active Id','11'),('Pending Id','12'),('Token','10'),('Configs','11'),('Total Size','11'),('Version','13')]:
        check(re.search('"name"\\s*:\\s*"'+name+r'"\s*,\s*"id"\s*:\s*"0x'+tag+'"',svc),'field '+name)
    block=patch.split('@@ -101,')[1].split('@@ -138,')[0]
    check('"Subscription ID"' in block and '"0x11"' in block and '"guint32"' in block,'DSDS subscription layout')
    refs=['arch/arm64/boot/dts/qcom/sm8150-regulator.dtsi','drivers/regulator/rpmh-regulator.c']
    dt,driver=[board_refs.source(n).read_text() for n in refs]
    check(all('"'+rail+'"' in dt for rail in ('ldoa5','ldoc3')) and 'RPMH_REGULATOR_REG_VRM' in driver,'RPMh references')
    return dict(service=36,version=1,instance=0,queries=[34,36,40],indication_16='QMI_PROTOCOL_ERROR_NOT_PROVISIONED',
                inputs=[dict(repo=r,revision=v,path=p,blob=b) for r,v,p,b in SOURCES],
                rails=rails(),rail_sources={p:board_refs.FILES[p] for p in refs},xiaomi_revision=board_refs.REV,
                proposed_qlink_labels='https://lists.openwall.net/linux-kernel/2025/11/04/1699')

def evidence(text):
    """Expose state and cross-ID equality only. Never export configuration IDs."""
    def rows(names):
        pat='p1pdc: '+' '.join(k+r'=(-?\d+)' for k in names.split())+r'(?=\s|$)'
        return [dict(zip(names.split(),row)) for row in sorted({tuple(map(int,m)) for m in re.findall(pat,text)})]
    starts=[
        dict(zip(('pass','mode','uim','slot'),r)) for r in sorted({tuple(map(int,m)) for m in
          re.findall(r'p1pdc: begin pass=(\d+) mode=(\d+) uim=(\d+) slot=(\d+)(?=\s|$)',text)})]
    rails=[dict(zip(('stage','rail','valid','mv','enable','mode'),r)) for r in sorted({tuple(map(int,m)) for m in
        re.findall(r'p1pdc: vrm stage=(\d+) rail=(\d+) valid=(\d+) mv=(\d+) enable=(\d+) mode=(\d+)(?=\s|$)',text)})]
    tx=rows('pass step mode msg kind sub rsp err ind code timeout ok active pending same prior count listed size version')
    keys={(v['pass'],v['step']):v for v in tx}
    bound='p1pdc: bound service=36 version=1 instance=0 peer=1' in text
    clean=bool(bound and 'p1pdc: end pass=2 finished=1 failed=0 rejected=0 pending=0' in text and
               'p1pdc: complete pass=2' in text and len(keys)==len(tx) and
               not re.search(r'p1pdc: (?:rejected |withdrawn|lookup failed|send failed)',text))
    def matched(item):
        i=item['step']
        return (0<=i<10 and item['msg']==(34 if i<4 else 36 if i<6 else 40)
                and item['kind']==int(i not in (0,4,6)) and item['sub']==({2:0,3:1}.get(i,-1))
                and item['rsp']==item['ind']==1 and not item['timeout'] and not item['err']
                and item['ok']==int(not item['code']))
    complete=bool(clean and len(starts)==2 and starts[0]['pass']==1 and starts[0]['mode'] in (3,5) and
              starts[1]=={'pass':2,'mode':1,'uim':4,'slot':2} and
              all(matched(r) and r['pass'] in (1,2) and r['mode']==starts[r['pass']-1]['mode'] for r in tx)
              and all((p,i) in keys for p in (1,2) for i in range(6)))
    valid=bool(complete and all(keys[2,i]['ok'] and keys[2,i]['active'] and not keys[2,i]['pending']
             and (2,i+6) in keys and keys[2,i+6]['ok'] and keys[2,i+6]['size'] and keys[2,i+6]['version']
             for i in range(4)) and keys[2,4]['ok'] and keys[2,4]['listed']==1
             and keys[2,5]['ok'] and keys[2,5]['listed']==14)
    votes=bool(len(rails)==8 and {(r['stage'],r['rail']) for r in rails}=={(s,i) for s in range(4) for i in range(2)}
            and all(r['valid']==r['enable']==1 and r['mv']==(880,1200)[r['rail']] for r in rails))
    result=dict(bound=bound,starts=starts,transactions=tx,closed_clean=clean,query_pairs_complete=complete,
                selection_verified=valid,apss_votes=rails,apss_votes_nominal=votes,
                pending_subscriptions=sorted(r['sub'] for r in tx if r['pass']==2 and r['step'] in (2,3)
                                             and r['ok'] and r['pending']))

    if 'p1pdwatch:' in text:
        import pdc_watch
        result['delayed']=pdc_watch.evidence(text,result)
    return result

if __name__=='__main__':print('PDC references verified',verify()['queries'])
