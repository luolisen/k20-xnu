static struct {
    unsigned cfg,io,irq,writes,samples,fail,claimed,attempts;
    uint64_t high_at;
} sim;
static uint32_t wake_read(vm_offset_t addr) {
    assert(wake_case && dsp_lock);
    if(addr==0x23000)return sim.cfg;
    if(addr==0x23004)return sim.io;
    assert(addr==0x23008);return sim.irq;
}
static void wake_write(vm_offset_t addr,uint32_t v) {
    assert(wake_case && dsp_lock && pinmaps==1 && !pinunmaps && sim.claimed);
    ++sim.writes;
    if (sim.fail==10+sim.writes && sim.writes<=7)return;
    if(addr==0x23000){
        assert(!sim.io && (v==512||v==705||v==1));
        if(v==705)assert(elapsed>=21000 && sim.cfg==512);
        sim.cfg=v;
    }else{
        assert(addr==0x23004 && (v==0||v==2));
        if(v){
            assert(!sim.high_at && sim.cfg==705 && elapsed>=21000 && !p1_slim.lost);
            sim.high_at=elapsed;
        }
        sim.io=v?(sim.fail==8?2:3):0;
    }
}
bool hakios_raphael_codec_supply(unsigned i,uint32_t a[6]) {
    assert(!p1_slim_lock && sim.claimed && i==sim.samples%2);
    uint32_t s4[]={3,10,150,1800,1800,6},bob[]={41,5,134,3616,3616,6};
    memcpy(a,i?bob:s4,sizeof s4);
    sim.samples++;
    if(sim.fail==4+sim.samples && sim.samples<4)return false;
    if(sim.fail==9 && i)a[4]=3008;
    if(sim.fail==10 && !i)a[2]=0;
    if(sim.fail>=20 && sim.fail<=25 && sim.samples==sim.fail-19)p1_slim.lost=true;
    if(sim.fail>=26 && sim.fail<=31 && sim.samples==sim.fail-25)return false;
    if(sim.fail>=32 && sim.fail<44 && sim.samples==(sim.fail-32)/6+1)a[(sim.fail-32)%6]^=1;
    return true;
}
bool hakios_raphael_tavil_vote(bool want,unsigned *dirty) {
    assert(wake_case && dsp_lock && !p1_slim_lock);
    if(want){
        assert(!sim.claimed);
        if(sim.fail==4)return false;
        sim.claimed=1;*dirty=7;
    }else{
        assert(sim.claimed && !sim.io && sim.cfg==1);
        ++sim.attempts;if(sim.fail==18 && sim.attempts==1)return false;
        sim.claimed=0;*dirty=0;
    }
    return true;
}
static void wake_cases(void) {
    printf("WAKE TEST\n");
    wake_case=true;
    for(unsigned i=0;i<=46;++i){
        fault=i==44?LOST:i==45?TIMEOUT:i==46?NOPGD:TV11;
        reset();memset(&mock,0,sizeof(mock));memset(&xfer,0,sizeof(xfer));memset(&sim,0,sizeof(sim));
        sim.fail=i;sim.cfg=i==1?705:1;sim.io=i==2?1:0;sim.irq=i==3?227:226;
        mock.in_use=true;mock.reg[1]=0x40c;mock.reg[2]=0x45;mock.rx_len=7;
        p1_slim_mode=7;event(QRTR_NEW_SERVER,77,769,1,358);p1_slim_probe();
        assert(!p1_slim_lock && !dsp_lock && elapsed<=190000 && closes==1 && !sim.claimed);
        assert(maps==1 && unmaps==1 && pinmaps==1 && pinunmaps==1);
        if(i>=1&&i<=6)assert(!sim.writes);
        if(i>=4)assert(sim.cfg==1 && sim.io==0);
        if(i==0 || i==18 || i==19){
            assert(sim.writes==7 && sim.samples==6 && sim.high_at>=21000 && elapsed-sim.high_at>=40000);
            assert(xfer.index==7 && xfer.access==5 && strstr(trace,"known=1"));
        }
        if(i>=20 && i<=43)assert(!xfer.access);
        if(i==44)assert(p1_slim.lost && sends==2 && !sim.io);
        if(i>=44)assert(!xfer.access);
        printf("===%u===\n%s",i,trace);
    }
    mock.in_use=false;wake_case=false;
}
