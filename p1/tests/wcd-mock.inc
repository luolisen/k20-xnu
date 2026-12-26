/* Independent single-byte SLIMbus decoder. Never used by the phone build. */
enum { WC_GOOD,WC_NACK,WC_LOSS,WC_TIMEOUT,WC_BAD_FRAME,WC_WRONG_PAGE,WC_WRONG_ID,
       WC_REREAD,WC_TX_FIRST,WC_RX_FIRST,WC_NO_CLOCK,WC_RELEASE,WC_BUDGET,WC_DIRTY };
static struct {
    uint8_t mem[65536],pg,tid;
    unsigned idx,issue,at,own,attempts,addr,counts[65536],data[32],steps;
    uint64_t settle;
} wc;
bool hakios_raphael_tavil_clock(bool acquire,unsigned *dirty) {
    assert(!p1_slim_lock && dsp_lock && sim.claimed && sim.io==3);
    if(acquire) {
        assert(!wc.own && wc.mem[0x202]&1);
        if(wc.issue==WC_NO_CLOCK)return false;
        wc.own=*dirty=1;
        return wc.issue!=WC_DIRTY;
    }
    assert(wc.own && *dirty);
    ++wc.attempts;
    if(wc.issue==WC_RELEASE && wc.attempts==1)return false;
    wc.own=*dirty=0;return true;
}
#ifdef P1_PCM_TEST
static void tx_put(unsigned off,uint32_t v);
#endif
static void wcd_put(unsigned off,uint32_t v) {
#ifdef P1_PCM_TEST
    if(p1_slim_mode==9){tx_put(off,v);return;}
#endif
    assert(p1_slim_mode==8 && sim.claimed && sim.cfg==705 && sim.io==3 && !p1_slim.lost);
    assert(off==48+4*xfer.words && xfer.words<2);
    xfer.req[xfer.words++]=v;
    if(xfer.words<2)return;
    xfer.words=0;
    const uint8_t *q=(const uint8_t *)xfer.req;
    assert(q[0]==6 && (q[1]==96 || q[1]==104) && q[2]==9 && !q[6] && !q[7]);
    bool wr=q[1]==104;
    unsigned p=wr?3:4,ec=q[p]+256*q[p+1],r=(ec>>4)-2048;
    assert(r<256 && (ec&15)==8);
    ++wc.idx;
    bool inject=wc.idx==wc.at;
    mock.reg[5]=wr?0x80000000u:0xc0000000u;
    unsigned addr=r+256*wc.pg;
    if(wr) {
        if(!r) {
            assert(q[5]==0 || q[5]==2 || q[5]==6 || q[5]==7 || q[5]==10 || q[5]==13);
            wc.pg=q[5];
        } else {
            static const unsigned reset[]={0x000901,0x071b19,0x071c15,0x001105,0x001107,0x000903,0x000907,0x001103};
            if(wc.steps<8) {
                assert((addr*256+q[5])==reset[wc.steps]);
                if(wc.steps==2)wc.settle=elapsed;
                if(wc.steps==3)assert(elapsed>=wc.settle+1000);
            } else {
                assert(addr==3||addr==0x66c||addr==0xaa3||addr==0xab3||addr==0xd82||addr==0xd42||
                       addr==2||addr==0x66b||addr==0x671||addr==0x202||addr==0x601||addr==0x711||
                       addr==0xd41||addr==17);
                if(addr==0x601 || addr==0x711)assert(wc.own);
                if(addr==17)assert(!wc.own && q[5]==4);
            }
            wc.mem[addr]=q[5];wc.steps++;
        }
    } else {
        assert(q[3]==++wc.tid);
        uint8_t *z=(uint8_t *)xfer.reply;
        memset(z,0,sizeof(xfer.reply));
        z[0]=5;z[1]=100;z[3]=q[3];z[4]=r?wc.mem[addr]:wc.pg;
        if(!r && wc.issue==WC_WRONG_PAGE)z[4]^=2;
        if(addr==0x21 && wc.issue==WC_WRONG_ID)z[4]=0;
        if(addr==3 && wc.issue==WC_REREAD && wc.mem[3])z[4]=0;
        if(wc.issue==WC_TX_FIRST || wc.issue==WC_RX_FIRST) {
            mock.reg[5]=wc.issue==WC_TX_FIRST?0x80000000u:0x40000000u;
            xfer.later=0xc0000000u^mock.reg[5];
        }
    }
    if(inject) {
        if(wc.issue==WC_NACK)mock.reg[5]|=1u<<26;
        if(wc.issue==WC_LOSS)p1_slim.lost=true;
        if(wc.issue==WC_TIMEOUT)mock.reg[5]=0;
        if(wc.issue==WC_BAD_FRAME){mock.reg[5]=0xc0000000u;xfer.reply[0]=0x01006405;}
        if(wc.issue==WC_BUDGET)elapsed+=1000001;
    }
}
static void wc_case(unsigned issue,unsigned at,int discovery) {
    reset();fault=discovery;memset(&wc,0,sizeof wc);memset(&mock,0,sizeof mock);
    memset(&sim,0,sizeof sim);memset(&xfer,0,sizeof xfer);
    wc.issue=issue;wc.at=at;wc.tid=6;wc.mem[0x21]=1;wc.mem[0x23]=8;wc.mem[0x24]=1;
    sim.cfg=1;sim.irq=226;wake_case=true;
    mock.in_use=true;mock.reg[1]=0x40c;mock.reg[2]=0x45;mock.rx_len=7;
    p1_slim_mode=8;event(QRTR_NEW_SERVER,77,769,1,358);p1_slim_probe();
    assert(!p1_slim_lock && !dsp_lock && !sim.claimed && !wc.own && sim.cfg==1 && !sim.io);
    assert(closes==1 && maps==1 && unmaps==1 && pinmaps==1 && pinunmaps==1);
    assert(sim.writes==7 && elapsed<=1200000);
    if(discovery!=TV11){assert(!wc.idx && !strstr(trace,"P1wcd:"));return;}
    assert(strstr(trace,"P1wcd: end"));
    bool success=issue==WC_GOOD || issue==WC_TX_FIRST || issue==WC_RX_FIRST;
    assert(!!strstr(trace,"P1wcd: stop code=0 ")==success);
    if(success) {
        assert(wc.mem[9]==7 && wc.mem[17]==4 && wc.mem[3]==5 && !wc.pg && !(wc.mem[0x202]&1));
        assert(!(wc.mem[0x601]&0xc0) && !(wc.mem[0x711]&0x81) && wc.attempts==1);
        assert(strstr(trace,"checks=28 waits=3") && strstr(trace,"release=1 dirty=0 down=1"));
    }else if(at)assert(wc.idx==at);
}
