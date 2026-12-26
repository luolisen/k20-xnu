#define P1_PCM_TEST 1
#define P1_WCD_TEST 1
#define main test_all_slim
#include "slim.c"
#undef main
static struct {
    uint8_t port[512];
    unsigned cmds,fail,at,preflight,idx,until;
    uint64_t bias;
} hw;
static void tx_put(unsigned off,uint32_t v){
    assert(p1_slim_mode==9 && sim.claimed && sim.cfg==705 && sim.io==3 && !p1_slim.lost);
    assert(off==48+4*xfer.words && xfer.words<3);
    xfer.req[xfer.words++]=v;
    const uint8_t *b=(const uint8_t *)xfer.req;
    if(xfer.words<((b[0]&31u)+3)/4)return;
    xfer.words=0;hw.idx++;
    uint8_t *r=(uint8_t *)xfer.reply;
    memset(r,0,32);
    mock.reg[5]=0xc0000000u;
    if(wc.tid==254)wc.tid=6;
    if(b[2]==255){
        unsigned tid=++wc.tid;
        assert(wc.own && hw.cmds<8);
        uint8_t m[5][12]={{71,44,255,9,7,135,tid},{71,44,255,9,8,136,tid},
            {74,33,255,9,36,32,131,tid,135,136},{69,36,255,tid,9},{71,35,255,137,tid,135,136}};
        unsigned cmd=b[1]==44?b[4]-7:b[1]==33?2:b[1]==36?3:4;
        assert(cmd<=4 && !memcmp(b,m[cmd],(b[0]&31u)));
        if(!hw.fail){const unsigned order[]={0,1,2,3,2,3,4,3};assert(cmd==order[hw.cmds]);}
        if(cmd<=1) {
            unsigned p=cmd+7;
            assert(hw.port[0x1f0+p]==2 && hw.port[0x100+4*p]==128 && hw.port[0x101+4*p]==1 && hw.port[0x50+p]==5);
            assert((hw.port[50]&128) && (hw.port[51]&1));
            assert(wc.mem[0x610]==133 && wc.mem[0x60e]==133 && wc.mem[0x625]==98 && wc.mem[0x622]==98);
            assert(wc.mem[0xaa1]==52 && wc.mem[0xab1]==52);
            assert(wc.mem[0xd29]==3 && wc.mem[0xd2a]==1);
        }
        r[0]=197;r[1]=37;r[3]=tid;r[4]=32;
        ++hw.cmds;
        if(hw.fail==11 && cmd==3)mock.reg[5]|=0x11000000;
        if(hw.fail==12 && cmd==3){mock.reg[5]=0x81000000;xfer.later=0x50000000;}
        if(hw.fail==13 && cmd==3)mock.reg[5]|=0x05000000;
        if(hw.cmds==hw.at){
            if(hw.fail==1)r[4]=0;
            if(hw.fail==2)r[3]++;
            if(hw.fail==3)r[1]++;
            if(hw.fail==4)r[0]=196;
            if(hw.fail==5)mock.reg[5]=0x80000000u;
            if(hw.fail==6)p1_slim.lost=true;
            if(hw.fail==7)mock.reg[5]=0x40000000u;
        }
        return;
    }
    assert(b[0]==6 && (b[1]==96 || b[1]==104) && (b[2]==9 || b[2]==10));
    bool wr=b[1]==104,ifd=b[2]==10;
    unsigned p=wr?3:4,ec=b[p]+256*b[p+1],reg=(ec>>4)-2048;
    assert((ec&15)==8 && reg<(ifd?512:256));
    unsigned addr=ifd?reg:wc.pg*256+reg;
    uint8_t *dst=ifd?&hw.port[addr]:reg?&wc.mem[addr]:&wc.pg;
    if(ifd) {
        static const unsigned allowed[]={50,51,54,55,119,120,503,504,284,285,288,289,87,88};
        unsigned k=0;while(k<14 && allowed[k]!=reg)k++;
        assert(k<14 && wc.own && (!wr || k<2 || k>5));
        if(!hw.preflight)hw.preflight=hw.idx;
    }
    if(wr){
        if(!ifd && addr==0x622 && (b[5]&64))hw.bias=elapsed;
        if(!ifd && addr==0x610 && (b[5]&128))assert(hw.bias && elapsed-hw.bias>=1000);
        *dst=b[5];mock.reg[5]=0x80000000u;
    }else{
        assert(b[3]==++wc.tid);r[0]=5;r[1]=100;r[3]=b[3];r[4]=*dst;
    }
    if(hw.fail==8 && hw.idx==hw.at)mock.reg[5]|=1u<<26;
    if(hw.fail==9 && hw.idx==hw.at)p1_slim.lost=true;
    if(hw.fail==10 && hw.idx==hw.at)mock.reg[5]=0;
}
static void handset(unsigned problem,unsigned at,unsigned pcm_failure) {
    reset();fault=TV11;memset(&wc,0,sizeof wc);memset(&mock,0,sizeof mock);
    memset(&sim,0,sizeof sim);memset(&xfer,0,sizeof xfer);memset(&hw,0,sizeof hw);
    memset(&fake,0,sizeof fake);memset(&p1_pcm,0,sizeof p1_pcm);
    memset(&p1_wcd_irq,0,sizeof p1_wcd_irq);hw.fail=problem;hw.at=at;fake.fail=pcm_failure;
    wc.tid=6;wc.mem[0x21]=1;wc.mem[0x23]=8;wc.mem[0x24]=1;
    sim.cfg=1;sim.irq=226;wake_case=true;
    mock.in_use=true;mock.reg[1]=0x40c;mock.reg[2]=0x45;mock.rx_len=7;
    p1_slim_mode=9;event(QRTR_NEW_SERVER,77,769,1,358);p1_slim_probe();
    assert(!p1_slim_lock && !dsp_lock && !sim.claimed && !wc.own && sim.cfg==1 && !sim.io);
    assert(closes==1 && maps==1 && unmaps==1 && pinmaps==1 && pinunmaps==1 && !handler);
    assert(sim.writes==7 && elapsed<6000000 && fake.got==fake.put);
    p1_pcm_after_shutdown();
    if(problem>=8 && !hw.cmds)assert(hw.idx==at || hw.idx>at);
    if(problem==13)assert(p1_wcd_irq.last_bad && !fake.post);
    if(problem==11 || problem==12)assert(p1_wcd_irq.reconfigs==3 && p1_wcd_irq.changes==3 && !p1_wcd_irq.last_bad);
    if(!problem || problem==11 || problem==12){
        if(!problem && !pcm_failure)puts(trace);
        assert(!wc.pg && wc.mem[17]==4 && !wc.mem[0x202] && !wc.mem[0x601] && !(wc.mem[0x711]&129));
        assert(strstr(trace,"P1wcd: stop code=0 ") && strstr(trace,"checks=28 waits=3") && wc.tid<255);
        assert(hw.cmds==8 && strstr(trace,"remove=3 restored=1 off=1"));
        for(unsigned i=0;i<512;i++)assert(!hw.port[i]);
        assert(!(wc.mem[0x610]&128) && !(wc.mem[0x60e]&128) && !(wc.mem[0x625]&192) && !(wc.mem[0x622]&192));
        assert(!(wc.mem[0xaa1]&48) && !(wc.mem[0xab1]&48));
        assert(!!strstr(trace,"pcm=1 closed=1")==(!pcm_failure || pcm_failure==7 || pcm_failure==8));
    }
    if(problem==1){
        assert(strstr(trace,"nack=1") && strstr(trace,"P1wcd: stop code=0 "));
        if(at==3 || at==4)assert(p1_pcm.frames==144000);
        if(at==1 || at==2 || at==5 || at==6)assert(!fake.post);
    }
    if(problem>=2 && problem<=7)assert(hw.cmds==at && !strstr(trace,"P1wcd: stop code=0 "));
}
int main(void){
    (void)wc_case;
    handset(0,0,0);unsigned n=hw.idx;
    for(unsigned i=1;i<=21;i++)handset(0,0,i);
    for(unsigned k=11;k<=13;k++)handset(k,0,0);
    for(unsigned k=1;k<=7;k++)for(unsigned i=1;i<=8;i++)handset(k,i,0);
    for(unsigned k=8;k<=10;k++)for(unsigned i=1;i<=n;i++)handset(k,i,0);
    printf("handset test: %u transfers, 56 manager faults, 21 DSP faults passed\n",n);
}
