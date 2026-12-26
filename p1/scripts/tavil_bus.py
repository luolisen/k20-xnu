"""Verify the exact NGD address and read-only WCD934x discovery frames against Raphael."""
import os,re,json
from snapshot import ROOT,check
from store_recovery import write_json
import board_refs as refs,board_inputs as board,tavil_inputs as tavil,ngd_inputs as ngd

def verify():
    ngd.check_protocol()
    file_hashes={}
    def src(name):
        f=refs.source(name);file_hashes[name]=refs.FILES[name]
        return f.read_text(encoding='latin1')
    tree=board.tree();facts=tavil.nodes(tree,src);c=tree[tavil.CODEC]
    pgd,ifd=(c[k] for k in ('elemental-addr','qcom,cdc-slim-ifd-elemental-addr'))
    check((pgd.hex(),ifd.hex())==('000150021702','000050021702'),'Tavil EA mismatch')
    p=src('drivers/pinctrl/qcom/pinctrl-sm8150.c')
    base,span=board.cells(tree['/soc/pinctrl@03000000']['reg'])[:2];pin=facts['reset_gpio']
    offset=tavil.define(p,'SOUTH')+pin*tavil.define(p,'REG_SIZE')
    check(base==0x3000000 and pin==143 and base+offset==0x3d8f000 and span>=offset+0x1000 and
          '[143] = PINGROUP(143, SOUTH, pri_mi2s,' in p,'unexpected codec pin page')
    for field,expr in [('ctl_reg','base + REG_SIZE * id'),('io_reg','base + 0x4 + REG_SIZE * id'),
            ('intr_cfg_reg','base + 0x8 + REG_SIZE * id'),('oe_bit','9'),('mux_bit','2'),
            ('in_bit','0'),('out_bit','1'),('intr_enable_bit','0')]:
        check('.'+field+' = '+expr+',' in ' '.join(p.split()),'pin layout '+field)
    bus=src('drivers/slimbus/slimbus.c');reg=src('drivers/slimbus/slim-msm-ngd.c')
    defs=src('drivers/slimbus/slim-msm.h');api=src('include/linux/slimbus/slimbus.h')
    for key,v in [('SLIM_USR_MC_ADDR_QUERY',13),('SLIM_USR_MC_ADDR_REPLY',14)]:
        check(tavil.define(defs,key)==v,'address service opcode')
    for key,v in [('SLIM_MAX_TXNS',256),('SLIM_MSG_MT_DEST_REFERRED_USER',2),
                  ('SLIM_MSG_MT_SRC_REFERRED_USER',6),('SLIM_MSG_MT_CORE',0),
                  ('SLIM_MSG_MC_REQUEST_VALUE',96),('SLIM_MSG_MC_REPLY_VALUE',100),
                  ('SLIM_MSG_DEST_LOGICALADDR',0)]:
        check(tavil.define(api,key)==v,'SLIMbus value '+key)
    la=reg.split('static int ngd_get_laddr(',1)[1].split('static void ngd_slim_setup',1)[0]
    check(all(x in la for x in ('SLIM_MSG_MT_DEST_REFERRED_USER','txn.la = SLIM_LA_MGR;',
          'memcpy(&wbuf[1], ea, elen);','txn.mc = SLIM_USR_MC_ADDR_QUERY;',
          'txn.rl = 11;','txn.len = 7;','txn.la == 0xFF')) and
          'txn->la = buf[10];' in reg and 'memcmp(&buf[4], failed_ea, 6)' in reg and
          'dev->ctrl.txnt[buf[3]]' in reg and 'slim_msg_response(&dev->ctrl, &buf[4], tid,' in reg,
          'address protocol changed')
    check('u8 sizetocode[16] = {0, 1, 2, 3,' in bus and
          'txn->ec = ((sl | (1 << 3)) | ((msg->start_offset & 0xFFF) << 4));' in bus and
          'DEFINE_SLIM_LDEST_TXN(txn_stack, mc, len, 6, rbuf, wbuf, sbdev->laddr)' in bus,'element frame')
    codec='audio-kernel/asoc/codecs/'
    core=src(codec+'wcd9xxx-core.c');helper=src(codec+'wcd9xxx-utils.c')
    check(tavil.define(core,'WCD9XXX_REGISTER_START_OFFSET')==2048 and
          'msg.start_offset = WCD9XXX_REGISTER_START_OFFSET + reg;' in core and
          'slim_request_val_element(' in core and tavil.define(helper,'PAGE_REG_ADDR')==0,'codec access')
    h=src('audio-kernel/include/asoc/wcd934x_registers.h')
    table=src(codec+'wcd934x/wcd934x-tables.c')
    defaults=src(codec+'wcd934x/wcd934x-regmap.c')
    for i in range(5):
        k='WCD934X_CHIP_TIER_CTRL_CHIP_ID_BYTE'+str(i-1) if i else 'WCD934X_PAGE0_PAGE_REGISTER'
        check(tavil.define(h,k)==(32+i if i else 0) and
              '[WCD934X_REG('+k+')] = WCD934X_READ' in table,'page or ID access')
        if i:
            values=set(int(v,16) for v in re.findall(r'\{\s*'+k+r',\s*(0x[0-9a-fA-F]+)\s*\}',defaults))
            check(values==[{0,1},{0},{8},{1}][i-1],'reference ID bytes changed')
    return dict(verified_source_blobs=file_hashes,revision=refs.REV,controller=facts['controller'],
        reset_gpio=pin,reset_page=hex(base+offset),codec_addresses_match=True,
        register_reads=[0,33,34,35,36],register_writes=[],gpio_writes=[],dma=False,
        limits=['Topology and frame construction only. A live address and register reply are needed to identify a codec.'])

if __name__=='__main__':
    os.umask(0o077)
    out=verify();write_json(ROOT/'evidence/p1/tavil-bus.json',out)
    print('verified',len(out['verified_source_blobs']),'source blobs, codec reset pin',out['reset_gpio'])
