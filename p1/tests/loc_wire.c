#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "p1-loc-wire.h"
static void test_inventory(void) {
    uint8_t buf[32];struct p1_loc_event e={0};
    uint8_t resp[16+12]={2,1,0,30,0,21,0,2,4,0,0,0,0,0,16,14};
    uint8_t full[31]={2,1,0,30,0,24,0,2,4,0,0,0,0,0,16,14,0,12,0};
    assert(p1_loc_read_request(buf,7,1,30)==7 && buf[3]==0x1e && buf[5]==0 && buf[6]==0);
    assert(p1_loc_read_request(buf,7,1,51)==7 && buf[3]==0x33 && !buf[5] && !buf[6]);
    for(unsigned i=0;i<96;i++) {
        full[19+i/8]=(uint8_t)(1u<<(i%8));
        assert(p1_loc_parse(full,sizeof(full),&e) && e.map_bytes==12);
        for(unsigned k=0;k<100;k++)assert(p1_loc_advertised(&e,k)==(k==i));
        full[19+i/8]=0;
    }
    for(unsigned i=0;i<sizeof(full);i++)assert(!p1_loc_parse(full,i,&e));
    full[19+6]=8;full[19+8]=2;
    assert(p1_loc_parse(full,sizeof(full),&e) && p1_loc_advertised(&e,51) && p1_loc_advertised(&e,65));
    full[10]=1;assert(p1_loc_parse(full,sizeof(full),&e) && !p1_loc_advertised(&e,51));
    full[17]=13;assert(!p1_loc_parse(full,sizeof(full),&e));
    assert(!p1_loc_parse(resp,sizeof(resp),&e));
    uint8_t fix[]={4,0,0,51,0,46,0,1,4,0,0,0,0,0,16,4,0,3,0,0,0,17,4,0,1,0,0,0,
        18,4,0,232,3,0,0,22,4,0,136,19,0,0,24,8,0,2,0,0,0,9,0,0,0};
    assert(p1_loc_parse(fix,sizeof(fix),&e) && e.caps.criteria==327 && e.caps.accuracy==3 &&
           e.caps.intermediate==1 && e.caps.interval==1000 && e.caps.timeout==5000 &&
           e.caps.power==2 && e.caps.between==9);
    fix[42]=18;assert(!p1_loc_parse(fix,sizeof(fix),&e));
    fix[42]=24;fix[43]=7;assert(!p1_loc_parse(fix,sizeof(fix),&e));
}
static void test_lpm(void) {
    uint8_t buf[32];struct p1_loc_event e={0};
    const uint8_t req[]={0,0x34,0x12,0x41,0,0,0};
    assert(p1_loc_read_request(buf,sizeof(req),0x1234,P1_LOC_GET_LPM)==sizeof(req));
    assert(!memcmp(buf,req,sizeof(req)));
    assert(!p1_loc_read_request(buf,6,1,P1_LOC_GET_LPM));
    assert(!p1_loc_read_request(buf,sizeof(buf),0,P1_LOC_GET_LPM));
    assert(!p1_loc_read_request(buf,sizeof(buf),1,0x40)); /* no write command */
    uint8_t ind[]={4,0,0,0x41,0,11,0,1,4,0,0,0,0,0,16,1,0,1};
    for(unsigned i=0;i<sizeof(ind);i++)assert(!p1_loc_parse(ind,i,&e));
    assert(p1_loc_parse(ind,sizeof(ind),&e) && !e.status && e.caps.lpm_present && e.caps.lpm);
    ind[17]=0;assert(p1_loc_parse(ind,sizeof(ind),&e) && e.caps.lpm_present && !e.caps.lpm);
    ind[17]=2;assert(!p1_loc_parse(ind,sizeof(ind),&e));
    ind[5]=7;assert(p1_loc_parse(ind,14,&e) && !e.status && !e.caps.lpm_present);
    ind[10]=3;assert(p1_loc_parse(ind,14,&e) && e.status==3 && !e.caps.lpm_present);
    ind[7]=8;assert(!p1_loc_parse(ind,14,&e));
}
static void test_m1(void){
    uint8_t buf[128]={0};struct p1_loc_event e={0};
    static const uint8_t req[]={0,0xcd,0xab,31,0,5,0,1,2,0,34,0};
    assert(p1_loc_start_fields(buf,12,0xabcd)==12 && !memcmp(buf,req,12));
    assert(!p1_loc_start_fields(buf,11,1) && !p1_loc_start_fields(buf,12,0));
    uint8_t resp[]={2,1,0,31,0,13,0,2,4,0,0,0,0,0,0x10,3,0,2,255,4};
    assert(p1_loc_parse(resp,sizeof(resp),&e) && p1_loc_can_m1(&e));
    assert(e.request_bytes==2 && e.request_mask==0x4ff);
    for(unsigned k=0;k<16;k++){
        p1_loc_set16(resp+18,1u<<k);
        assert(p1_loc_parse(resp,sizeof(resp),&e) && p1_loc_can_m1(&e)==(k==10));
    }
    resp[19]=4;resp[10]=1;
    assert(p1_loc_parse(resp,sizeof(resp),&e) && !p1_loc_can_m1(&e));
    resp[10]=0;resp[14]=0x11;
    assert(p1_loc_parse(resp,sizeof(resp),&e) && !p1_loc_can_m1(&e));
    resp[14]=0x10;resp[17]=1;
    assert(!p1_loc_parse(resp,sizeof(resp),&e));
    resp[17]=33;assert(!p1_loc_parse(resp,sizeof(resp),&e));
    resp[17]=2;
    for(size_t i=0;i<sizeof(resp);i++)assert(!p1_loc_parse(resp,i,&e));
    assert(!p1_loc_m1_start(buf,49,1) && !p1_loc_m1_start(buf,sizeof(buf),0));
    assert(p1_loc_m1_start(buf,50,7)==50 && p1_loc_u16(buf+5)==43);
    assert(buf[3]==0x22 && buf[39]==0x1a && p1_loc_u16(buf+40)==8 && p1_loc_u64(buf+42)==1);
}
static void test_xtra(void) {
    uint8_t servers[180]={3};unsigned at=1;
    for (unsigned i=0;i<3;i++) {
        char uri[56];int n=snprintf(uri,sizeof(uri),"https://path%u.xtracloud.net/xtra3Mgrcej.bin",i+1);
        assert(n>0 && (size_t)n<sizeof(uri));
        servers[at++]=(uint8_t)n;memcpy(servers+at,uri,(size_t)n);at+=(unsigned)n;
    }
    struct p1_loc_capabilities c={0};
    assert(p1_loc_servers(&c,servers,at) && p1_loc_modem_urls(&c) && c.format==0x888 && c.provider==0xba9);
    c.provider=0xbaa;assert(!p1_loc_modem_urls(&c));
    c.provider=0x9ab;c.format=0x884;assert(!p1_loc_modem_urls(&c));
    uint8_t wrapper[24+2049]={0};memcpy(wrapper,"P1XTRA01",8);wrapper[8]=23;
    p1_loc_set16(wrapper+16,2049);wrapper[20]=8;
    assert(p1_loc_orbits(wrapper,sizeof(wrapper),23)==2049);
    assert(p1_loc_orbits(wrapper,sizeof(wrapper),23+21600)==2049);
    assert(!p1_loc_orbits(wrapper,sizeof(wrapper),23+21601) && !p1_loc_orbits(wrapper,sizeof(wrapper),22));
    assert(!p1_loc_orbits(wrapper,sizeof(wrapper)-1,23) && !p1_loc_orbits(NULL,sizeof(wrapper),23));
    wrapper[20]=7;assert(!p1_loc_orbits(wrapper,sizeof(wrapper),23));
    static uint8_t payload[131072];uint8_t frame[1053];
    for (unsigned i=0;i<sizeof(payload);i++) payload[i]=(uint8_t)(i*51+i/13);
    const unsigned sizes[]={1024,1025,2048,50818,65535,65536,131071,131072};
    for (unsigned i=0;i<sizeof(sizes)/sizeof(sizes[0]);i++) {
        unsigned size=sizes[i],total=(size+1023)/1024,done=0;
        for (unsigned part=1;part<=total;part++) {
            unsigned count=size-done>1024?1024:size-done;
            assert(!p1_loc_transfer(frame,28+count,7,payload,size,part));
            assert(p1_loc_transfer(frame,sizeof(frame),7,payload,size,part)==29+count);
            assert(frame[0]==0 && p1_loc_u16(frame+1)==7 && p1_loc_u16(frame+3)==0xa7 &&
                   p1_loc_u16(frame+5)==22+count && frame[7]==1 && p1_loc_u16(frame+8)==4 &&
                   p1_loc_u32(frame+10)==size && frame[14]==2 && p1_loc_u16(frame+15)==2 &&
                   p1_loc_u16(frame+17)==total && frame[19]==3 && p1_loc_u16(frame+20)==2 &&
                   p1_loc_u16(frame+22)==part && frame[24]==4 && p1_loc_u16(frame+25)==count+2 &&
                   p1_loc_u16(frame+27)==count && !memcmp(frame+29,payload+done,count));
            done+=count;
        }
        assert(done==size && !p1_loc_transfer(frame,sizeof(frame),7,payload,size,total+1));
    }
    assert(!p1_loc_transfer(frame,sizeof(frame),7,payload,2048,0));
    assert(!p1_loc_transfer(frame,sizeof(frame),0,payload,2048,1));
    assert(!p1_loc_transfer(frame,sizeof(frame),7,payload,131073,1));
    uint8_t ind[]={4,0,0,0xa7,0,23,0,1,4,0,0,0,0,0,16,2,0,50,0,17,8,0,31,0,0,0,0,0,0,0};
    struct p1_loc_event e={0};
    assert(p1_loc_parse(ind,sizeof(ind),&e) && !e.status && e.has_orbit_part && e.orbit_part==50 && e.orbit_mask==31);
    for (unsigned i=0;i<sizeof(ind);i++)assert(!p1_loc_parse(ind,i,&e));
    ind[17]=0;assert(!p1_loc_parse(ind,sizeof(ind),&e));
    ind[17]=1;ind[19]=16;assert(!p1_loc_parse(ind,sizeof(ind),&e));
}
int main(void){
    test_inventory();
    test_lpm();
    test_m1();
    test_xtra();
    uint8_t buf[128]={0};struct p1_loc_event e={0};
    for (unsigned j=0;j<65536;j++)
        assert(!!p1_loc_read_request(buf,sizeof(buf),1,(uint16_t)j)==(j==30||j==51||j==54||j==55||j==65||j==191));
    assert(!p1_loc_read_request(buf,6,1,54) && !p1_loc_read_request(buf,7,0,55));
    uint8_t origin[128]={4,0,0,54,0,0,0,1,4,0,0,0,0,0,0x10,8,0,0,0,2,0,0,4,0,0,0x11,0,0,1,0};
    const char *url="https://xtrapath1.izatcloud.net/xtra3grcej.bin";
    size_t ulen=strlen(url);
    memcpy(origin+30,url,ulen);
    origin[29]=(uint8_t)ulen;origin[26]=(uint8_t)(2+ulen);origin[5]=(uint8_t)(23+ulen);
    assert(p1_loc_parse(origin,30+ulen,&e) && e.caps.max_file==131072 && e.caps.chunk==1024 &&
           e.caps.servers==1 && e.caps.https==1 && e.caps.format==4 && e.caps.provider==1);
    origin[30+ulen-1]='X';assert(p1_loc_parse(origin,30+ulen,&e) && !e.caps.provider && !e.caps.format);
    origin[29]++;assert(!p1_loc_parse(origin,30+ulen,&e));origin[29]--;
    origin[28]=4;assert(!p1_loc_parse(origin,30+ulen,&e));
    uint8_t board[170]={3};unsigned cursor=1;
    const char *paths[]={"https://path2.xtracloud.net/xtra3grcej.bin",
                         "https://path1.xtracloud.net/xtra3Mgrbeji.bin",
                         "https://path3.xtracloud.net/xtra3grcej.bin"};
    for (int j=0;j<3;j++) {
        unsigned len=(unsigned)strlen(paths[j]);
        board[cursor++]=(uint8_t)len;memcpy(board+cursor,paths[j],len);cursor+=len;
    }
    struct p1_loc_capabilities c={0};
    assert(p1_loc_servers(&c,board,cursor) && c.https==7 && c.provider==0xb9a && c.format==0x474 &&
           c.board_domains==7 && c.board_urls==7);
    board[cursor-1]='X';memset(&c,0,sizeof(c));
    assert(p1_loc_servers(&c,board,cursor) && c.board_domains==7 && c.board_urls==3 && c.provider==0x9a);
    board[2+8+7]='Z';memset(&c,0,sizeof(c));
    assert(p1_loc_servers(&c,board,cursor) && c.board_domains==6 && c.board_urls==2);
    for(unsigned j=0;j<cursor;j++){memset(&c,0,sizeof(c));assert(!p1_loc_servers(&c,board,j));}
    assert(!p1_loc_metric_ok(INT32_MAX) && p1_loc_metric_ok(-99) && p1_loc_metric_ok(0));
    uint8_t validity[]={4,1,0,55,0,20,0,1,4,0,0,0,0,0,0x10,10,0,1,2,0,0,0,0,0,0,24,0};
    assert(p1_loc_parse(validity,sizeof(validity),&e) && e.caps.since==513 && e.caps.hours==24);
    uint8_t systems[]={4,0,0,191,0,28,0,1,4,0,0,0,0,0,16,4,0,0,0,0,0,18,4,0,101,0,0,0,21,4,0,100,0,0,0};
    assert(p1_loc_parse(systems,sizeof(systems),&e) && e.caps.known==37 && e.caps.enabled==1 &&
           e.caps.disabled==4 && e.caps.unsupported==32);
    for(size_t j=0;j<sizeof(systems);j++)assert(!p1_loc_parse(systems,j,&e));
    struct p1_loc_cycle cycle={0};
    assert(p1_loc_cycle_report(&cycle,3,100) && !p1_loc_cycle_idle(&cycle,8000099));
    assert(p1_loc_cycle_report(&cycle,1,1000100) && cycle.continued==1);
    assert(!p1_loc_cycle_idle(&cycle,9000100) && !cycle.restart);
    assert(p1_loc_cycle_report(&cycle,3,10000000));
    assert(p1_loc_cycle_idle(&cycle,18000000) && cycle.restart);
    assert(!p1_loc_cycle_idle(&cycle,18000001));
    cycle.restarts=2;
    assert(p1_loc_cycle_report(&cycle,3,20000000) && p1_loc_cycle_idle(&cycle,28000000) && !cycle.restart);
    assert(!p1_loc_cycle_report(&cycle,2,29000000));
    assert(!p1_loc_cycle_report(&cycle,4,30000000));
    assert(p1_loc_request(buf,18,1,33,false)==18 && buf[10]==0x83);
    assert(p1_loc_request(buf,18,2,33,true)==18 && !buf[10]);
    assert(p1_loc_request(buf,39,3,34,false)==39 && buf[10]==1 && buf[18]==0x11 && buf[21]==3 && buf[35]==0xe8);
    assert(p1_loc_request(buf,11,4,35,false)==11 && buf[10]==1);
    for (unsigned i=0;i<65536;i++)
        assert((p1_loc_request(buf,sizeof(buf),5,(uint16_t)i,false)!=0)==(i>=33 && i<=35));
    const uint8_t fix[]={4,1,0,36,0,64,0,1,4,0,0,0,0,0,2,1,0,1,
        16,8,0,0,0,0,0,0,0,0,0,17,8,0,0,0,0,0,0,0,0,0,18,4,0,0,0,128,63,
        35,4,0,1,0,0,0,37,8,0,1,0,0,0,0,0,0,0,44,3,0,1,1,0};
    assert(sizeof(fix)==71 && p1_loc_parse(fix,sizeof(fix),&e) && e.valid && e.used==1);
    for(size_t i=0;i<sizeof(fix);i++)assert(!p1_loc_parse(fix,i,&e));
    for(size_t j=0;j<sizeof(fix);j++) for(unsigned v=0;v<256;v++) {
        memcpy(buf,fix,sizeof(fix));buf[j]=(uint8_t)v;
        bool ok=p1_loc_parse(buf,sizeof(fix),&e);
        if(j==17 && v!=1) assert(!ok);
        if(j==50 && !(v&1))assert(!ok || !e.valid);
    }
    uint8_t sv[39]={4,0,0,37,0,32,0,16,29,0,1,0x88};
    sv[22]=2;sv[38]=0x41;
    assert(p1_loc_parse(sv,sizeof(sv),&e) && e.search==1 && !e.tracking);
    sv[22]=3;
    assert(p1_loc_parse(sv,sizeof(sv),&e) && e.visible==1 && e.tracking==1 && e.signal==1);
    sv[11]|=0x11;sv[15]=6;sv[26]=3;
    assert(p1_loc_parse(sv,sizeof(sv),&e) && e.sv_systems==32 && e.track_systems==32 && e.alm==1 && e.eph==1);
    sv[11]=0x88;
    assert(p1_loc_parse(sv,sizeof(sv),&e) && !e.sv_systems && !e.track_systems && !e.alm && !e.eph);
    uint8_t extended[40]={0};memcpy(extended,sv,sizeof(sv));extended[5]=33;extended[7]=17;extended[8]=30;
    assert(p1_loc_parse(extended,sizeof(extended),&e) && e.expanded && e.tracking==1 && e.signal==1);
    sv[10]=2;assert(!p1_loc_parse(sv,sizeof(sv),&e));
    uint8_t ack[]={2,1,0,33,0,7,0,2,4,0,0,0,0,0};
    assert(p1_loc_parse(ack,sizeof(ack),&e) && !e.result && !e.error);
    ack[1]=0;assert(!p1_loc_parse(ack,sizeof(ack),&e));
    assert(p1_loc_setup(buf,14,1,0x4a,0)==14 && buf[10]==4);
    assert(!p1_loc_setup(buf,25,1,0x38,0) && !p1_loc_setup(buf,25,1,0x3a,1));
    assert(p1_loc_setup(buf,25,3,0x38,1234567890123ull)==25 && p1_loc_u64(buf+10)==1234567890123ull);
    char sentence[64]="$GPGSV,1,1,02,01,40,120,30,02,38,210,32";unsigned x=0;
    for(size_t i=1;i<strlen(sentence);i++) x^=(unsigned)sentence[i];
    snprintf(sentence+strlen(sentence),5,"*%02X",x);unsigned view=0;bool valid=false;
    assert(p1_nmea_view((const uint8_t *)sentence,strlen(sentence),&view,&valid) && view==2 && valid);
    assert(p1_loc_query(buf,7,0x12,0x3b)==7 && buf[3]==0x3b && !buf[5] && !buf[6]);
    for (unsigned k=0;k<65536;k++) assert(!!p1_loc_query(buf,7,1,(uint16_t)k)==(k==59 || k==75));
    assert(!p1_loc_query(buf,6,1,59) && !p1_loc_query(buf,7,0,75));
    uint8_t mode[]={4,0,0,75,0,14,0,1,4,0,0,0,0,0,16,4,0,4,0,0,0};
    assert(p1_loc_parse(mode,sizeof(mode),&e) && e.has_value && e.value==4 && e.has_status && !e.status);
    mode[14]=0x11;assert(!p1_loc_parse(mode,sizeof(mode),&e));
    uint8_t epoch[4608]={4,0,0,38,0,0,0,1,0,0};
    struct p1_nmea_epoch x1;
    size_t n1=strlen(sentence);
    assert(p1_nmea_batch((uint8_t *)sentence,n1,&x1) && x1.good==1 && x1.cn==2);
    char gga[]="$GNGGA,,,,,,1,09,,,,,,,,*00";
    unsigned gx=0;size_t gl=strlen(gga);
    for (size_t z=1;z<gl-3;z++) gx^=(uint8_t)gga[z];
    snprintf(gga+gl-2,3,"%02X",gx);
    int nn=snprintf((char*)epoch+10,sizeof(epoch)-10,"%s\r\n%s\r\n%s\r\n$GPGGA,broken*12\n",sentence,gga,sentence);
    assert(nn>0 && nn<200);
    epoch[5]=(uint8_t)(nn+3);epoch[8]=(uint8_t)nn;
    assert(p1_loc_parse(epoch,(size_t)nn+10,&e) && e.epoch.good==3 && e.epoch.bad==1 && e.epoch.view==2 &&
           e.epoch.gsv==2 && e.epoch.gga==1 && e.epoch.used==9 && e.epoch.valid==1 && e.epoch.cn==4);
    for (int z=0;z<nn+10;z++) for (unsigned k=0;k<256;k++) {
        uint8_t save=epoch[z];epoch[z]=(uint8_t)k;
        (void)p1_loc_parse(epoch,(size_t)nn+10,&e);
        epoch[z]=save;
    }
    uint8_t multi[1200]={4,0,0,38,0,0,0,1,0,0,0x10,0,0};
    size_t tmp=13;
    for(unsigned j=0;j<24;j++) {memcpy(multi+tmp,sentence,n1);tmp+=n1;multi[tmp++]='\n';}
    multi[5]=(uint8_t)(tmp-7);multi[6]=(uint8_t)((tmp-7)>>8);
    multi[11]=(uint8_t)(tmp-13);multi[12]=(uint8_t)((tmp-13)>>8);
    assert(p1_loc_parse(multi,tmp,&e) && e.nmea_long && e.epoch.good==24 && e.epoch.cn==48);
    multi[10]=0x11;assert(!p1_loc_parse(multi,tmp,&e));multi[10]=0x10;
    multi[7]=0x20;assert(!p1_loc_parse(multi,tmp,&e));
    for (size_t i=10;i<sizeof(epoch);i++) epoch[i]=(i%3==0)?'$':0;
    assert(!p1_nmea_batch(epoch+10,sizeof(epoch)-10,&x1));
    sentence[2]='Q';assert(!p1_nmea_view((const uint8_t *)sentence,strlen(sentence),&view,&valid));
    assert(!p1_loc_reports(buf,17,1,true) && !p1_loc_reports(buf,sizeof(buf),0,true));
    assert(p1_loc_reports(buf,sizeof(buf),6,true)==18 && buf[3]==0x88 && buf[7]==0x10 && buf[8]==8 && buf[10]==31);
    assert(p1_loc_reports(buf,sizeof(buf),9,false)==18);
    for(unsigned j=10;j<18;j++)assert(buf[j]==0);
    uint8_t config_ind[]={4,0,0,0x88,0,7,0,1,4,0,0,0,0,0};
    assert(p1_loc_parse(config_ind,sizeof(config_ind),&e) && e.has_status && e.status==0);
    config_ind[7]=0x10;assert(!p1_loc_parse(config_ind,sizeof(config_ind),&e));
    /* One synthetic, IDL-sized measurement. Reject a partial or inconsistent array. */
    uint8_t meas[116]={4,0,0,0x86,0,109,0, 1,1,0,1, 2,1,0,1, 3,4,0,1,0,0,0, 0x1b,91,0,1};
    uint8_t *svmeas=meas+26;
    svmeas[3]=3;svmeas[14]=8;svmeas[22]=8;svmeas[27]=0x43;svmeas[28]=1;
    assert(p1_loc_parse(meas,sizeof(meas),&e) && e.constellation==1 && e.tracking_meas==1 &&
           e.observations==1 && e.fresh==1 && e.cn10==323 && e.meas_signal==1);
    assert(!e.has_signal_type && !e.has_agc_state);
    uint8_t rf[134]={0};memcpy(rf,meas,116);
    const uint8_t labels[]={0x1e,8,0,8,0,0,0,1,0,0,0,0x43,4,0,2,0,0,0};
    memcpy(rf+116,labels,sizeof(labels));rf[5]=127;
    assert(p1_loc_parse(rf,sizeof(rf),&e) && e.has_signal_type && e.signal_type==0x100000008ull &&
           e.has_agc_state && e.agc_state==2 && e.observations==1);
    rf[128]=3;assert(!p1_loc_parse(rf,sizeof(rf),&e));rf[128]=4;
    rf[117]=9;assert(!p1_loc_parse(rf,sizeof(rf),&e));
    uint8_t extra[221]={0};memcpy(extra,meas,116);memcpy(extra+116,meas+22,94);
    extra[5]=214;extra[116]=0x2e;extra[120+11]=0x0d;extra[120+19]=0x0d;
    uint8_t metrics[]={0x1f,8,0,0xff,0xff,0xff,0xff,0x00,0x01,0,0};
    memcpy(extra+210,metrics,11);
    assert(p1_loc_parse(extra,sizeof(extra),&e) && e.observations==2 && e.code==1 && e.edge==1 &&
           e.ms_known==1 && e.metrics==1 && e.agc100==-1 && e.bp100==256 && e.fresh==2);
    extra[119]=9;assert(!p1_loc_parse(extra,sizeof(extra),&e));extra[119]=1;
    extra[116]=0x1b;assert(!p1_loc_parse(extra,sizeof(extra),&e));
    svmeas[26]=0x80;
    assert(p1_loc_parse(meas,sizeof(meas),&e) && e.excluded==1 && !e.fresh && !e.tracking_meas && !e.cn10);
    for (size_t k=0;k<sizeof(meas);k++)assert(!p1_loc_parse(meas,k,&e));
    meas[25]=2;assert(!p1_loc_parse(meas,sizeof(meas),&e));
    meas[25]=1;meas[10]=2;assert(!p1_loc_parse(meas,sizeof(meas),&e));
    puts("LOC v02: request allowlist, lengths, session, SV, ACK and position mutations passed");
}
