/* Scripted hardware state; real QMI requests and real kernel MMIO code. */
static struct {
    uint32_t reg[64],cleared,tx[2];
    unsigned writes,submitted,tx_words,rx_words,rx_len,service_lost_at;
    bool in_use;
} mock;
enum { GOOD=60, REV, BUSY_CFG, BUSY_STAT, BUSY_EN, PENDING, BAD_RXQ, BAD_EN,
       BAD_CFG, BAD_INT, RX_SHORT, SILENT, NACK, TX_STALL, NO_ADDR, RX_TOO_EARLY,
       SERVICE_LOST, BAD_RESTORE, SPURIOUS_RX, MIXED, BAD_STATUS, RX_REPEAT,
       MIXED_OK, CORRUPT_VER, BUSY_ADDR, BAD_RX, LOST_TX, NGD_LAST };
static void tavil_put(unsigned,uint32_t);
static void tavil_pause(void);
static uint32_t tavil_word(unsigned);
static void ngd_pause(void){
    if(!mock.in_use || !mock.reg[0])return;
    assert(!p1_slim_lock && dsp_lock);
    if(fault>=100)tavil_pause();
    if((fault==SERVICE_LOST && !mock.submitted)||(fault==LOST_TX && mock.submitted)){
        mock.service_lost_at=reads;p1_slim.lost=true;
    }
}
static uint32_t ngd_read(vm_offset_t a){
    assert(p1_slim_lock && dsp_lock && !p1_slim.lost && p1_slim.transaction==2 && p1_slim.answered);
    if(a==0x10000)return fault==REV?0x2030000:fault==CORRUPT_VER?0xffffffffu:0x2020000;
    assert(a>=0x11000 && a<0x11100 && !(a&3));
    unsigned off=(unsigned)(a-0x11000);
    if(fault>=100 && mock.submitted && off>=112)return tavil_word(off);
    if(off==112){
        mock.rx_words++;
        if(fault==BAD_RX)return 0xffffffffu;
        if(fault==SPURIOUS_RX && !mock.cleared)return 0x000064c4u;
        return 0xc0u|mock.rx_len;
    }
    if(off>112){assert(off<=140);mock.rx_words++;return 0;}
    assert(off==0 || off==4 || off==8 || off==16 || off==20);
    if(off==16 && fault==BAD_EN && mock.writes==2)return 0;
    if(off==0 && fault==BAD_CFG && mock.writes==3)return 0;
    if(off==4 && fault==BAD_STATUS && mock.submitted)return 0xffffffffu;
    if(off==0 && fault==BAD_RESTORE && mock.writes>5 && !mock.reg[0])return 1;
    return mock.reg[off/4];
}
static void wr(vm_offset_t a,uint32_t v){
    if(wake_case && a>=0x20000){wake_write(a,v);return;}
    assert(p1_slim_lock && dsp_lock && !p1_slim.lost && sends==2 && maps==1 && !unmaps);
    assert(mock.in_use && p1_slim.transaction==2 && !p1_slim.waiting && p1_slim.answered);
    unsigned off=(unsigned)(a-0x11000);
    if(fault>=100 && mock.submitted && off>=48){tavil_put(off,v);return;}
    assert(off==0 || off==8 || off==16 || off==24 || off==48 || off==52);
    mock.writes++;
    if(off==24){
        assert(v && !(v&~mock.reg[5]));
        mock.reg[5]&=~v;
        if(fault==SPURIOUS_RX && !mock.cleared)mock.reg[5]=0x40000000;
        mock.cleared|=v;
    }else if(off==48 || off==52){
        assert(mock.reg[0]==1 && mock.reg[4]==0xfe000000u && (mock.reg[2]&0x10000));
        assert(mock.tx_words<2 && off==48+4*mock.tx_words && (mock.cleared&0x40000000));
        mock.tx[mock.tx_words++]=v;
        if(off==52){
            assert(mock.tx[0]==0xd9ff01c7 && mock.tx[1]==0x000101c5 && !mock.submitted);
            mock.submitted++;
            mock.reg[5]=fault==NACK?0x02000000:fault==TX_STALL?0:
                fault==MIXED?0x88000000:fault==RX_REPEAT||fault==MIXED_OK?0xc0000000:0x80000000;
            if(fault!=NO_ADDR)mock.reg[1]|=2;
        }
    }else{
        if(off==0 && v){
            assert(v==1 && mock.reg[4]==0xfe000000u && mock.reg[2]==0x10045);
            mock.reg[5]=fault==SILENT||fault==SERVICE_LOST?0:fault==BAD_INT?1:
                fault==RX_TOO_EARLY?0xc0000000:fault==MIXED_OK?0x51000000:0x40000000;
        }
        mock.reg[off/4]=v;
    }
}
static void settle(void){assert(mock.in_use && (p1_slim_lock || (wake_case && pinmaps && !pinunmaps)));}
static void ngd_cases(void){
    /* A stale, foreign or unsuccessful ACTIVE must never authorize MMIO. */
    for(unsigned i=0;i<11;i++){
        reset();
        p1_slim.peer=77;p1_slim.server=358;p1_slim.answered=true;
        p1_slim.transaction=2;p1_slim.request=P1_SLIM_POWER;
        if(i==0)p1_slim.result=1;
        if(i==1)p1_slim.error=1;
        if(i==2)p1_slim.answered=false;
        if(i==3)p1_slim.waiting=true;
        if(i==4)p1_slim.lost=true;
        if(i==5)p1_slim.transaction=1;
        if(i==6)p1_slim.transaction=3;
        if(i==7)p1_slim.peer=78;
        if(i==8)p1_slim.server=359;
        if(i==9)p1_slim.request=P1_SLIM_SELECT;
        struct p1_ngd_session probe={.peer=77,.port=358};
        lck_mtx_lock(&p1_slim_lock);assert(p1_ngd_granted(&probe)==(i==10));lck_mtx_unlock(&p1_slim_lock);
        assert(!reads && !maps && !probe.writes);
    }
    for(fault=GOOD;fault<NGD_LAST;fault++){
        reset();memset(&mock,0,sizeof(mock));mock.in_use=true;
        mock.reg[1]=0x40c;mock.reg[2]=0x45;mock.rx_len=fault==RX_SHORT?1:31;
        if(fault==BUSY_CFG)mock.reg[0]=1;
        if(fault==BUSY_STAT)mock.reg[1]|=1;
        if(fault==BUSY_ADDR)mock.reg[1]|=2;
        if(fault==BUSY_EN)mock.reg[4]=0x10000000;
        if(fault==PENDING)mock.reg[5]=0x80000000;
        if(fault==BAD_RXQ)mock.reg[2]=0xffffffffu;
        p1_slim_mode=4;event(QRTR_NEW_SERVER,77,769,1,358);p1_slim_probe();
        assert(!dsp_lock && !p1_slim_lock && maps==1 && unmaps==1 && closes==1 && elapsed<=1300000);
        bool lost=fault==SERVICE_LOST||fault==LOST_TX;
        bool readonly=(fault>=REV && fault<=BAD_RXQ)||fault==BUSY_ADDR||fault==CORRUPT_VER;
        bool ok=fault==GOOD||fault==SPURIOUS_RX||fault==RX_REPEAT||fault==MIXED_OK;
        assert((!mock.writes)==readonly && !!strstr(trace,"P1cap: done code=0 ")==ok);
        assert(sends==(lost?2:3) && !!strstr(trace,"restored=1")==(!readonly && !lost && fault!=BAD_RESTORE));
        if(lost)assert(mock.service_lost_at==(unsigned)reads && strstr(trace,"lost=1"));
        if(!lost && !readonly)assert(!mock.reg[0] && !mock.reg[4] && mock.reg[2]==0x45);
        if(ok)assert(mock.submitted==1 && mock.rx_words>=8 && strstr(trace,"laddr=1"));
        if(fault==SILENT||fault==RX_SHORT||fault==BAD_INT||fault==BAD_RX||fault==RX_TOO_EARLY)
            assert(!mock.submitted);
        if(fault==MIXED || fault==NACK)assert(strstr(trace,"code=7 ") && strstr(trace,"sent=0 "));
        if(fault==TX_STALL)assert(elapsed==100000 && strstr(trace,"code=10 "));
        if(fault==NO_ADDR)assert(elapsed==201000 && strstr(trace,"code=11 "));
        if(fault==SILENT)assert(elapsed==1000000 && strstr(trace,"code=9 "));
        if(fault==BAD_RESTORE)assert(strstr(trace,"code=12 "));
        printf("===%d===\n%s",fault,trace);
    }
    for(unsigned len=0;len<32;len++){
        fault=GOOD;reset();memset(&mock,0,sizeof(mock));mock.in_use=true;
        mock.reg[1]=0x40c;mock.reg[2]=0x45;mock.rx_len=len;
        p1_slim_mode=4;event(QRTR_NEW_SERVER,77,769,1,358);p1_slim_probe();
        assert(mock.submitted==(len>=2) && mock.rx_words==(len<2?1:(len+3)/4));
        assert(!mock.reg[0] && !mock.reg[4] && mock.reg[2]==0x45 && !p1_slim_lock);
    }
    mock.in_use=false;
    printf("NGD: %u controller cases and all 32 RX lengths verified\n",(unsigned)(NGD_LAST-GOOD));
}
