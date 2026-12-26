"""Validate firmware and mappings against the running phone, not the upstream SKU."""
import json,struct,re
from snapshot import ROOT,check
from pack_ram import S,P
from ios_images import digest
import board,board_refs,ram,store_recovery
def geometry():
    dt=ram.PRE/'live.dtb'
    check(digest(dt)==json.loads((ram.PRE/'snapshot.json').read_text())['files']['live.dtb']['sha256'],'DT changed')
    tree=board.parse(dt.read_bytes());c=board.cells
    mem=sorted((lo,hi-lo) for lo,hi in board.ranges(tree['/memory']['reg']))
    check(len(mem)==3 and all(sz>0 and (lo|sz)%4096==0 and lo+sz<=1<<36 for lo,sz in mem) and
          all(lo+n<=b for (lo,n),(b,m) in zip(mem,mem[1:])),'invalid DDR map')
    imem=c(tree['/soc/ipa_smmu_ap']['qcom,additional-mapping'])
    check(imem==[0x146bd000,0x146bd000,0x2000],'wrong IMEM')
    return tree,mem
def verify(mode):
    check(mode in (4,5,6),'IPA mode')
    tree,mem=geometry();c=board.cells
    node=tree['/soc/qcom,ipa@1e00000'];pas=tree['/soc/qcom,ipa_fws']
    check(c(node['reg'])==[0x1e00000,0x34000,0x1e04000,0x28000] and c(node['qcom,ipa-hw-ver'])==[15] and
          c(node['qcom,ipa-hw-mode'])==[0] and c(node['qcom,ee'])==[0],'IPA hardware')
    res=tree['/reserved-memory/pil_ipa_fw_region']
    check(res['phandle']==pas['memory-region'] and board.ranges(res['reg'])==[(0x98f00000,0x98f10000)] and
          pas['qcom,firmware-name']==b'ipa_fws\0' and c(pas['qcom,pas-id'])==[15] and 'no-map' in res,'IPA PAS layout')
    smmu=tree['/soc/apps-smmu@0x15000000']
    for kind,sid in [('ap',0x520),('uc',0x522)]:
        check(c(tree['/soc/ipa_smmu_'+kind]['iommus'])==c(smmu['phandle'])+[sid,0],'IPA stream ID')
    private=P/'private/vendor';manifest=json.loads((private/'manifest.json').read_text())
    def read(name):
        rec=manifest['ipa/'+name];p=private/'ipa'/name
        check(p.resolve()==p and rec['size']==p.stat().st_size and digest(p)==rec['sha256'] and
              rec['source']=='/vendor/firmware/'+name and digest(Path('/Volumes/K20P1Build/build/userland/sysroot-radio/fw')/name)==digest(p),'wrong IPA firmware')
        return p.read_bytes()
    hdr=read('ipa_fws.mdt')
    check(hdr[:7]==b'\x7fELF\1\1\1' and struct.unpack_from('<I',hdr,28)[0]==52 and
          struct.unpack_from('<HHH',hdr,40)==(52,32,5) and len(hdr)==212+struct.unpack_from('<I',hdr,84+16)[0],'IPA MDT')
    spans=[]
    for i in range(2,5):
        typ,off,va,pa,n,sz,flags,align=struct.unpack_from('<8I',hdr,52+32*i)
        check(typ==1 and flags&(1<<27) and (va,sz)==[(0x1e08000,0x6000),(0x1e5e000,0x80),(0x1e5e080,0x140)][i-2] and
              len(read('ipa_fws.b%02d'%i))==n and 0<n<=sz and pa+sz<=65536 and all(pa>=hi or pa+sz<=lo for lo,hi in spans),'wrong IPA segment')
        spans.append((pa,pa+sz))
    check(spans[0][0]==0,'unexpected IPA relocation')
    p=(S/'kernel/bsd/dev/hakios.raphael-ipa-platform.h').read_text()
    mapped=[tuple(int(x,16) for x in row) for row in re.findall(r'\{(0x[0-9a-f]+)ull,\s*(0x[0-9a-f]+)ull\}',p.split('static const uint64_t memory[][2]={')[1].split('};')[0])]
    if mode>=5:check(mapped==mem,'IPA identity map is from another RAM SKU')
    ref=board_refs.source('arch/arm64/boot/dts/qcom/sm8150.dtsi').read_text()
    check('qcom,ipa-hw-ver = <15>' in ref and 'qcom,pas-id = <0xf>' in ref,'reference IPA')
    result=dict(dt_pas_and_reservation=True,ipa_version='4.1',segments=len(spans),staging_bytes=(max(y for x,y in spans)+4095)&~4095,
        device_fw_verified=True,streams_and_imem=True,ram_map_matches=mapped==mem,ddr_regions=len(mem),
        ddr_bytes=sum(n for lo,n in mem),source=board_refs.REV)
    store_recovery.write_json(ROOT/'evidence/p1/ipa-inputs.json',result)
    return result
from pathlib import Path
if __name__=='__main__':print(verify(4))

def verify_gsi():
    """Match the Raphael command path to the pinned vendor sources and device DT."""
    tree,_=geometry()
    check(board.cells(tree['/soc/qcom,ipa@1e00000']['reg'])[2:]==[0x1e04000,0x28000],'GSI aperture')
    files=['drivers/platform/msm/gsi/'+n for n in ('gsi_reg_v1.h','gsi.h','gsi.c')]
    files+=['include/linux/msm_gsi.h','drivers/platform/msm/ipa/ipa_v3/ipa_utils.c']
    regs,private,driver,api,platform=[board_refs.source(path).read_text() for path in files]
    regs=regs.replace('\\\n',' ')
    offsets={k:int(n,16) for k,n in re.findall(r'#define GSI_(\w+)_OFFS\([^)]*\)\s+\(GSI_GSI_REG_BASE_OFFS \+ (0x[0-9a-fA-F]+) ',regs)}
    code=(S/'kernel/bsd/dev/hakios.raphael-gsi-regs.h').read_text()
    have={k:int(n,16) for k,n in re.findall(r'#define (\w+) (0x[0-9a-fA-F]+)u',code)}
    for k in ('GSI_STATUS','CH_CMD','EV_CH_CMD','CNTXT_INTSET','CNTXT_TYPE_IRQ_MSK',
              'CNTXT_SRC_CH_IRQ_MSK','CNTXT_SRC_EV_CH_IRQ_MSK','CNTXT_SRC_CH_IRQ_CLR',
              'CNTXT_SRC_EV_CH_IRQ_CLR','CNTXT_GLOB_IRQ_EN','CNTXT_GSI_IRQ_EN','CNTXT_SRC_IEOB_IRQ_MSK',
              'ERROR_LOG','ERROR_LOG_CLR','CNTXT_GLOB_IRQ_STTS'):
        key='GSI_CH_CMD' if k=='CH_CMD' else k.replace('SRC_CH_IRQ','SRC_GSI_CH_IRQ')
        check(offsets.get('EE_n_'+key)==have[k],k+' register mismatch')
    for k,v in {'V2_0_EE_n_GSI_HW_PARAM_2':0x1f040,'EE_n_GSI_CH_k_CNTXT_0':0x1c000,
            'EE_n_EV_CH_k_CNTXT_0':0x1d000,'EE_n_GSI_CH_k_QOS':0x1c05c,'EE_n_GSI_CH_k_SCRATCH_0':0x1c060,
            'EE_n_GSI_CH_k_DOORBELL_0':0x1e000,'EE_n_GSI_CH_k_DOORBELL_1':0x1e004,
            'EE_n_EV_CH_k_DOORBELL_0':0x1e100,'EE_n_EV_CH_k_DOORBELL_1':0x1e104}.items():
        check(offsets.get(k)==v,'wrong V1 address '+k)
    for reg in ('GSI_NUM_EV_PER_EE_BMSK 0x1f00','GSI_NUM_CH_PER_EE_BMSK 0xf8'):
        check('GSI_V2_0_EE_n_GSI_HW_PARAM_2_'+reg in regs,'wrong EE width')
    for source,values in ((private,{'GSI_RE_NOP':4,'GSI_CH_START':1,'GSI_CH_STOP':2,
        'GSI_CH_RESET':9,'GSI_CH_DE_ALLOC':10,'GSI_EVT_DE_ALLOC':10}),
        (api,{'GSI_EVT_CHTYPE_GPI_EV':2,'GSI_CHAN_PROT_GPI':2,'GSI_CHAN_EVT_SUCCESS':1,'GSI_CHAN_EVT_EOT':2,'GSI_XFER_FLAG_EOT':512})):
        for key,value in values.items():
            actual=re.search(r'\b'+key+r'\s*=\s*(0x[0-9a-fA-F]+|[0-9]+)',source)
            check(actual and int(actual[1],0)==value,'wrong enum '+key)
    for end,fields in [('APPS_CMD_PROD',(5,4,20,24)),('APPS_LAN_CONS',(10,5,9,9)),
                       ('APPS_WAN_PROD',(2,3,16,32)),('APPS_WAN_CONS',(11,6,9,9))]:
        part=platform.split('[IPA_4_1][IPA_CLIENT_'+end+']')[1].split('}')[0]
        check(','.join(str(n) for n in fields)+',IPA_EE_AP' in re.sub(r'\s','',part),'unexpected IPA endpoint')
    check('GSI_RE_NOP' in driver and driver.count('write order MUST be MSB followed by LSB')>=2,'missing vendor doorbell order')
    check('qcom,mhi-event-ring-id-limits' not in tree['/soc/qcom,ipa@1e00000'],'reserved MHI event rings')
    check('GSI_EE_n_CNTXT_GLOB_IRQ_STTS_ERROR_INT_BMSK 0x1' in regs and
          re.search(r'if \(gsi_ctx->per.ver >= GSI_VER_1_2\)\s+gsi_writel\(0, gsi_ctx->base \+\s+GSI_EE_n_ERROR_LOG_OFFS\(gsi_ctx->per.ee\)\)',driver),
          'GSI registration error latch rule')
    facts=dict(ee=0,ipa='4.1',gsi='2.0',layout='V1',command_channel=4,command_endpoint=5,
        ap_endpoint_count=4,command_element='GPI NOP',doorbell_order='MSB then LSB',source=board_refs.REV,
        blobs={n:board_refs.FILES[n] for n in files})
    store_recovery.write_json(ROOT/'evidence/p1/gsi-inputs.json',facts)
    return facts

def verify_pairs():
    prev=json.loads((ROOT/'evidence/p1/ios-55.json').read_text())
    ipa=prev['ipa'];gsi=ipa['gsi_probe']
    check(prev['run']=='20261219T225531Z' and prev['complete_final_log'] and not prev['kernel_panic_in_received_log']
          and prev['returned_store']['installed_slot_verified'] and gsi['complete'] and gsi['event']['type']==36
          and gsi['event']['code']==2 and gsi['event']['pointer_match'] and not gsi['nop']['errors']
          and gsi['cleanup']==dict(released=1,masks_restored=1,channel_state=0,event_state=0)
          and ipa['streams_detached'] and ipa['votes_restored'] and ipa['pas_stopped'] and ipa['disabled_bank_verified'],
          'GSI single ring and cleanup evidence required')
    regs=board_refs.source('drivers/platform/msm/gsi/gsi_reg_v1.h').read_text().replace('\\\n',' ')
    defs={k:int(n,16) for k,n in re.findall(r'#define GSI_(\w+)_OFFS\([^)]*\)\s+\(GSI_GSI_REG_BASE_OFFS \+ (0x[0-9a-fA-F]+) ',regs)}
    for name,base in [('GSI_CH',0x1c000),('EV_CH',0x1d000)]:
        for i in (2,3,4,5):
            check(defs.get('EE_n_'+name+'_k_CNTXT_'+str(i))==base+4*i,'ring base/pointer registers')
    return True

def pair_evidence(text):
    def records(expr,fields):
        values=sorted(set(re.findall('p1ee: '+expr,text)))
        return [dict(zip(fields.split(),(int(v,0) for v in row))) for row in values]
    setup=records(r'setup index=(\d+) id=(\d+) event=(\d+) ch=(\d+) ev=(\d+) ok=(\d+)','index id ring ch ev ok')
    release=records(r'release index=(\d+) ch=(\d+) ev=(\d+) ok=(\d+) errors=(\d+)','index ch ev ok errors')
    end=records(r'clean=(\d+) owned=(\d+) masks=(\d+) hw=(0x[0-9a-f]+|0) error_irq=(\d+)','clean owned masks hw error_irq')
    complete=setup==[dict(index=i,id=n,ring=i,ch=1,ev=1,ok=1) for i,n in enumerate((4,5,3,6))]
    complete=complete and release==[dict(index=i,ch=0,ev=0,ok=1,errors=0) for i in range(4)]
    complete=complete and end==[dict(clean=1,owned=0,masks=1,hw=0,error_irq=0)]
    stopped='p1ee: four pairs released=1 starts=0 transfers=0' in text
    return dict(setup=setup,release=release,cleanup=end,zero_start_diagnostic=stopped,
                complete=bool(complete and stopped and 'p1gsi: complete and SMMU fault-free' in text))
