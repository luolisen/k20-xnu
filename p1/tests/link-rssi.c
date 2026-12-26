#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "p1-rssi.h"

int main(void)
{
    struct p1_rssi_session s={0};
    struct p1_rssi_message m;
    assert(P1_RSSI_EVENT==39);
    assert(!p1_rssi_prepare(&s,0,true,-65,0,0,&m));
    p1_rssi_link(&s,true);
    uint64_t first=s.epoch;
    assert(!p1_rssi_prepare(&s,first,false,-65,0,0,&m));
    assert(!p1_rssi_prepare(&s,first,true,0,0,0,&m));
    assert(!p1_rssi_prepare(&s,first,true,1,0,0,&m));
    assert(!p1_rssi_prepare(&s,first,true,-128,0,0,&m));
    assert(!p1_rssi_prepare(&s,first,true,-129,0,0,&m));
    for(int dbm=-127;dbm<0;dbm++){
        memset(&m,0x5a,sizeof(m));
        assert(p1_rssi_prepare(&s,first,true,dbm,UINT64_C(0x100000013),41,&m));
        /* A transient delivery error must leave the sample retryable. */
        assert(p1_rssi_prepare(&s,first,true,dbm,UINT64_C(0x100000013),41,&m));
        assert(m.valid==1 && m.dbm==dbm && m.tx_frames==19 && m.rx_frames==41);
        for(unsigned i=0;i<sizeof(m);i++){
            if(!i || (i>=4 && i<8) || i==28 || i==36)continue;
            assert(((const uint8_t *)&m)[i]==0);
        }
        assert(fwrite(&m,sizeof(m),1,stdout)==1);
        s.last=dbm;
        assert(!p1_rssi_prepare(&s,first,true,dbm,20,42,&m));
    }
    p1_rssi_link(&s,false);
    assert(!p1_rssi_prepare(&s,s.epoch,true,-65,0,0,&m));
    p1_rssi_link(&s,true);
    assert(!p1_rssi_prepare(&s,first,true,-1,0,0,&m));
    assert(p1_rssi_prepare(&s,s.epoch,true,-1,0,0,&m));
    return 0;
}
