#include <assert.h>
#include <stdio.h>
#include "p1-pdc.h"
static struct p1_pdc_tx tx(unsigned msg){
    return (struct p1_pdc_tx){.transaction=0x0201,.token=0x04030201,.message=msg,.kind=1,.sub=-1};
}
int main(void){
    uint8_t buf[277]={0};
    struct p1_pdc_id ids[4]={{0},{.length=3,.bytes={7,0,8}},{.length=1,.bytes={2}},{0}};
    struct p1_pdc_tx q=tx(34);q.sub=1;
    const uint8_t get[]={0,1,2,34,0,21,0,1,4,0,1,0,0,0,16,4,0,1,2,3,4,17,4,0,1,0,0,0};
    assert(p1_pdc_encode(&q,NULL,buf,sizeof buf)==sizeof get && !memcmp(buf,get,sizeof get));
    for(unsigned i=0;i<sizeof get;i++)assert(!p1_pdc_encode(&q,NULL,buf,i));
    q.sub=0;assert(p1_pdc_encode(&q,NULL,buf,sizeof buf)==28 && buf[24]==0);
    q.kind=0;assert(!p1_pdc_encode(&q,NULL,buf,sizeof buf));
    for(unsigned i=0;i<=0xffff;i++){
        q=tx(i);
        if(i==34 || i==36 || i==40)continue;
        assert(!p1_pdc_encode(&q,NULL,buf,sizeof buf));
        assert(!p1_pdc_encode(&q,ids+1,buf,sizeof buf));
    }
    q=tx(40);assert(!p1_pdc_encode(&q,NULL,buf,sizeof buf));
    ids[0].length=255;assert(p1_pdc_encode(&q,ids,buf,sizeof buf)==sizeof buf && p1_pd16(buf+8)==260);
    assert(!p1_pdc_encode(&q,ids,buf,sizeof buf-1));
    uint8_t rsp[]={2,1,2,34,0,7,0,2,4,0,0,0,0,0};
    uint8_t ind[]={4,0,0,34,0,24,0,1,2,0,0,0,16,4,0,1,2,3,4,17,4,0,3,7,0,8,18,2,0,1,9};
    for(unsigned i=0;i<sizeof ind;i++){
        q=tx(34);assert(p1_pdc_decode(&q,ind,i,ids)!=1 && !q.indication);
    }
    q=tx(34);rsp[1]++;assert(!p1_pdc_decode(&q,rsp,sizeof rsp,ids));rsp[1]--;
    ind[15]++;assert(!p1_pdc_decode(&q,ind,sizeof ind,ids));ind[15]--;
    ind[22]++;assert(p1_pdc_decode(&q,ind,sizeof ind,ids)<0);ind[22]--;
    ind[26]=17;assert(p1_pdc_decode(&q,ind,sizeof ind,ids)<0);ind[26]=18;
    ind[12]=20;assert(p1_pdc_decode(&q,ind,sizeof ind,ids)<0);ind[12]=16;
    assert(p1_pdc_decode(&q,ind,sizeof ind,ids)==1 && !p1_pdc_ok(&q));
    assert(!p1_pdc_decode(&q,ind,sizeof ind,ids));
    assert(p1_pdc_decode(&q,rsp,sizeof rsp,ids)==1 && p1_pdc_ok(&q));
    assert(p1_pdmatch(&q.result.active,ids[1].bytes,3) && q.result.pending.length==1);
    q=tx(34);rsp[10]=1;rsp[12]=41;
    assert(p1_pdc_decode(&q,rsp,sizeof rsp,ids)==1 && q.error==41);
    assert(p1_pdc_decode(&q,ind,sizeof ind,ids)==1 && !p1_pdc_ok(&q));
    rsp[10]=rsp[12]=0;
    uint8_t list[]={4,0,0,36,0,30,0,1,2,0,0,0,16,4,0,1,2,3,4,17,15,0,2,
                    1,0,0,0,3,7,0,8,1,0,0,0,1,2};
    q=tx(36);assert(p1_pdc_encode(&q,NULL,buf,sizeof buf)==21 && buf[7]==16 && buf[14]==17);
    list[22]++;assert(p1_pdc_decode(&q,list,sizeof list,ids)<0);list[22]--;
    list[23]=0;assert(p1_pdc_decode(&q,list,sizeof list,ids)<0);list[23]=1;
    assert(p1_pdc_decode(&q,list,sizeof list,ids)==1 && q.result.count==2 && q.result.listed==6);
    uint8_t info[]={4,0,0,40,0,26,0,1,2,0,0,0,16,4,0,1,2,3,4,
                    17,4,0,12,0,0,0,19,4,0,100,1,0,0};
    q=tx(40);rsp[3]=40;
    assert(p1_pdc_decode(&q,rsp,sizeof rsp,ids)==1 && !p1_pdc_ok(&q));
    assert(p1_pdc_decode(&q,info,sizeof info,ids)==1 && p1_pdc_ok(&q));
    assert(q.result.version==356 && q.result.size==12);
    q=tx(40);info[10]=41;assert(p1_pdc_decode(&q,info,sizeof info,ids)==1 && q.ind_error==41 && !q.result.has_size);
    puts("PASS PDC");
}
