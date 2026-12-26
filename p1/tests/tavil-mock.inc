/* Byte-exact manager requests and register reads, independently decoded. */
enum { TV10=100,TV11,TVBADID,NOPGD,NOIFD,DUPLA,WRONGEA,NOTID,TRUNC,NEGATIVE,
       BADPAGE,TXERR,REGERR,REPLYFIRST,TXFIRST,TIMEOUT,LOST,UNEXPECTED,
       NOREPLY,WRONGLA,WRONGMC,READTID,REGLENGTH,REGTYPE,LASTTV };
static struct {
    uint32_t req[3],reply[8],later;
    unsigned words,index,access;
} xfer;
static uint32_t tavil_word(unsigned off){
    assert(off>=112 && off<=140 && off%4==0);
    return xfer.reply[(off-112)/4];
}
static void tavil_pause(void){
    if(fault==LOST && xfer.index==1)p1_slim.lost=true;
    if(xfer.later){mock.reg[5]=xfer.later;xfer.later=0;}
}
#ifdef P1_WCD_TEST
static void wcd_put(unsigned,uint32_t);
#endif
static void tavil_put(unsigned off,uint32_t v){
    assert(mock.reg[0]==1 && mock.reg[4]==0xfe000000 && !mock.reg[5] && !p1_slim.lost);
    assert(!pinmaps || pinunmaps || wake_case);
    unsigned i=xfer.index;
#ifdef P1_WCD_TEST
    if(i==7) {wcd_put(off,v);return;}
#endif
    assert(i<7 && xfer.words<3 && off==48+xfer.words*4);
    xfer.req[xfer.words++]=v;
    if(xfer.words<(i<2?3:2))return;
    const uint8_t *b=(const uint8_t *)xfer.req;
    assert(b[3]==i);
    uint8_t *z=(uint8_t *)xfer.reply;
    memset(z,0,sizeof(xfer.reply));
    if(i<2){
        uint8_t expected[]={0x4a,0x0d,0xff,(uint8_t)i,0,(uint8_t)!i,0x50,2,0x17,2,0,0};
        assert(!memcmp(b,expected,sizeof(expected)));
        z[0]=0xcb;z[1]=14;z[3]=(uint8_t)i;memcpy(z+4,expected+4,6);z[10]=(uint8_t)(9+i);
        if((fault==NOPGD && !i)||(fault==NOIFD && i))memset(z+4,0,6);
        if(fault==WRONGEA)z[7]^=1;
        if(fault==TRUNC)z[0]=0xca;
        if(fault==NOTID)z[3]++;
        if(fault==DUPLA)z[10]=9;
        if(fault==NEGATIVE)z[10]=255;
        if(fault==WRONGLA)z[10]=0;
        if(fault==WRONGMC)z[1]++;
        if(fault==UNEXPECTED)z[0]=0x0b;
    }else{
        static const uint8_t gold[5][2]={{8,128},{24,130},{40,130},{56,130},{72,130}};
        assert(b[0]==6 && b[1]==0x60 && b[2]==9 && !memcmp(b+4,gold[i-2],2) && !b[6] && !b[7]);
        uint8_t values[]={0,0,(uint8_t)(fault==BADPAGE?2:0),(uint8_t)(fault==TV11?1:0),0,8,1};
        z[0]=5;z[1]=0x64;z[3]=(uint8_t)i;z[4]=values[i];xfer.access++;
        if(fault==TVBADID && i==6)z[4]=2;
        if(fault==READTID)z[3]++;
        if(fault==REGLENGTH)z[0]=4;
        if(fault==REGTYPE)z[0]=0xc5;
    }
    xfer.index++;xfer.words=0;
    mock.reg[5]=0xc0000000;
    if(fault==TXERR || (fault==REGERR && i==4))mock.reg[5]|=1u<<25;
    if(fault==TIMEOUT||fault==LOST)mock.reg[5]=0;
    if(fault==NOREPLY)mock.reg[5]=0x80000000;
    if(fault==REPLYFIRST){mock.reg[5]=0x40000000;xfer.later=0x80000000;}
    if(fault==TXFIRST){mock.reg[5]=0x80000000;xfer.later=0x40000000;}
}
static void tavil_cases(void){
    printf("TAVIL TEST\n");
    for(fault=TV10;fault<LASTTV;fault++){
        reset();memset(&mock,0,sizeof(mock));memset(&xfer,0,sizeof(xfer));
        mock.in_use=true;mock.reg[1]=0x40c;mock.reg[2]=0x45;mock.rx_len=7;
        p1_slim_mode=5;event(QRTR_NEW_SERVER,77,769,1,358);p1_slim_probe();
        assert(!p1_slim_lock && !dsp_lock && elapsed<=103000 && closes==1);
        assert(maps==1 && unmaps==1 && pinmaps==1 && pinunmaps==1);
        bool known=fault==TV10||fault==TV11||fault==REPLYFIRST||fault==TXFIRST;
        assert(!!strstr(trace,"known=1")==known);
        if(known||fault==TVBADID)assert(xfer.index==7 && xfer.access==5);
        if(fault==BADPAGE||fault==READTID||fault==REGLENGTH||fault==REGTYPE)assert(xfer.access==1);
        if(fault==REGERR)assert(xfer.access==3);
        if((fault>=NOPGD && fault<=NEGATIVE)||fault==WRONGLA||fault==TXERR||fault==TIMEOUT||fault==NOREPLY||fault==LOST)
            assert(!xfer.access);
        assert(!!strstr(trace,"codec_access=1")==!!xfer.access && strstr(trace,"codec_writes=0"));
        if(fault!=LOST)assert(!mock.reg[0] && !mock.reg[4] && mock.reg[2]==0x45 && sends==3);
        else assert(sends==2 && strstr(trace,"lost=1"));
        printf("===%d===\n%s",fault,trace);
    }
    mock.in_use=false;
}
