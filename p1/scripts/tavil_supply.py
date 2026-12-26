"""Bind read-only PMIC observations to Raphael, distinguish a vote from actual status."""
import re,os
from snapshot import check,ROOT
from store_recovery import write_json
import board_refs as refs,board_inputs as board,tavil_inputs as tv,tavil_bus,rtc

def verify():
    rtc.reference()
    tavil_bus.verify()
    tree=board.tree();blobs={}
    def src(name):
        blobs[name]=refs.FILES[name]
        return refs.source(name).read_text('latin1')
    def prop(v,k,n):
        check(board.cells(v[k])==[n],'unexpected '+k)
    s4=tree['/soc/regulator-pm8150-s4']
    check(s4['compatible']==b'qcom,stub-regulator\0' and s4['regulator-name']==b'pm8150_s4\0','s4 parent')
    for k in ('regulator-min-microvolt','regulator-max-microvolt'):prop(s4,k,1800000)
    base='/soc/rpmh-regulator-bobc1'
    check(tree[base]['qcom,resource-name']==b'bobc1\0' and
          tree[base]['qcom,regulator-type']==b'pmic5-bob\0','BOB resource')
    v=tree[base+'/regulator-pm8150l-bob']
    for k,n in [('regulator-min-microvolt',3008000),('regulator-max-microvolt',4000000),
                ('qcom,init-voltage',3312000),('qcom,init-mode',0)]:prop(v,k,n)
    supply=tv.nodes(tree,src)['supply_requirements']
    check([s['voltage_uv'] for s in supply]==[[1800000]*2]*5+[[3300000]*2] and
          [s['rail'] for s in supply]==['pm8150_s4']*5+['pm8150l_bob'],'codec static inputs')
    regs=src(tv.SOC+'sm8150-regulator.dtsi')
    check('pm8150_s4: regulator-pm8150-s4' in regs and 'pm8150l_bob: regulator-pm8150l-bob' in regs and
          'qcom,resource-name = "bobc1"' in regs,'VRM input')
    dr=src('drivers/regulator/rpmh-regulator.c')
    for key,mode in [('PASS',2),('PFM',4),('AUTO',6),('PWM',7)]:
        check(tv.define(dr,'RPMH_REGULATOR_MODE_PMIC5_BOB_'+key)==mode,'BOB modes')
    result=[]
    for part,sid,peripheral,kind,sub,val in [('pm8150',1,0x1d,3,10,1800),('pm8150l',5,0xa0,41,5,3296)]:
        node=rtc.DT+'/qcom,'+part+'@'+str(sid)
        check(board.cells(tree[node]['reg'])==[sid,0] and tree[node]['compatible']==b'qcom,spmi-pmic\0','SPMI SID')
        full=src('drivers/spmi/simulator/'+part+'-sim.c')
        table={int(a,16):(int(b,16),c) for a,b,c in re.findall(
            r'\{(0x[\da-fA-F]+), (0x[\da-fA-F]+), SPMI_SIM_PERM_(\w+)\}',full)}
        address=(1<<16)+(peripheral<<8)
        offsets=(4,5,8,64,65,66,67,69)
        check(all(address+i in table and table[address+i][1].startswith('R') for i in offsets),
              'read window is not defined')
        def default(i):return table[address+i][0]
        check((default(4),default(5))==(kind,sub) and default(64)+256*default(65)==val,'group/type')
        result.append(dict(pmic=part,ppid=hex((sid<<8)|peripheral),type=kind,subtype=sub,read_offsets=offsets))
    return dict(groups=result,spmi_ee=0,writes=[],verified_blobs=blobs,source=refs.REV,
        limits=['MiCode register tables define readable offsets and expected types. Their defaults are not live data.',
                'The PM8150L group and bobc1 request are reported separately. No voltage is inferred from a vote.'])

VOTE=re.compile(r'^P1supply: vote valid=([01]) mv=(\d+) enable=(\d+) mode=(\d+) writes=0$',re.M)
RAIL=re.compile(r'^P1supply: rail=([01]) valid=([01]) type=(\d+) sub=(\d+) status=(\d+) set=(\d+) actual=(\d+) mode=(\d+) writes=0$',re.M)
def parse(t,right):
    v=list(VOTE.finditer(t));rs=list(RAIL.finditer(t))
    check(t.count('P1supply:')==3 and len(v)==1 and len(rs)==2 and
          v[0].start()<rs[0].start()<rs[1].start()<right,'incomplete or reordered supply records')
    vote=dict(zip(('valid','mv','enable','mode'),map(int,v[0].groups()),strict=True))
    check(vote['enable']<2 and vote['mode']<8 and vote['mv']<=65535,'invalid voltage request')
    rails=[]
    for i,m in enumerate(rs):
        row=dict(zip('rail valid type sub status set actual mode'.split(),map(int,m.groups()),strict=True))
        check(row['rail']==i and max(row[k] for k in ('type','sub','status','mode'))<=255 and
              max(row['set'],row['actual'])<=65535 and
              ((row['type'],row['sub'])==((41,5) if i else (3,10)) if row['valid'] else
               not any(row[k] for k in ('status','set','actual','mode'))),'invalid raw supply')
        rails.append(row)
    return dict(vote=vote,raw=rails,writes=0,read_complete=bool(vote['valid'] and all(r['valid'] for r in rails)))
if __name__=='__main__':
    os.umask(0o077)
    v=verify();write_json(ROOT/'evidence/p1/tavil-supply.json',v);print('readable groups',v['groups'])
