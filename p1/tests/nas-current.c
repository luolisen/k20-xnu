/* Exercise the actual port owner's response and indication paths. */
#include <assert.h>
#include <string.h>
#define main inherited_tests
#include "test_nas.c"
#undef main
static const uint8_t served[]={
  2,1,0,0x24,0,31,0, 2,4,0,0,0,0,0,
  0x10,1,0,1, 0x12,8,0,0xf4,1,0,0,3,'L','A','B',
  1,6,0,1,1,1,2,1,8
};
int main(void) {
    assert(inherited_tests()==0);
    struct hakios_nas_state state={0},copy;
    assert(hakios_nas_apply(&state,served,sizeof served)==1);
    assert(state.registered && state.mcc==500 && state.mnc==0 && !strcmp(state.operator_name,"LAB"));
    copy=state;
    for(size_t i=0;i<sizeof served;i++){
        assert(hakios_nas_apply(&state,served,i)==-1);
        assert(!memcmp(&copy,&state,sizeof copy));
    }
    uint8_t buf[sizeof served+4];
    memcpy(buf,served,sizeof served);buf[25]=4;
    assert(hakios_nas_apply(&state,buf,sizeof served)==-1 && !memcmp(&copy,&state,sizeof state));
    memcpy(buf,served,sizeof served);buf[5]+=4;memcpy(buf+sizeof served,served+14,4);
    assert(hakios_nas_apply(&state,buf,sizeof buf)==-1 && !memcmp(&copy,&state,sizeof state));
    memcpy(buf,served,sizeof served);buf[18]=0x10;
    assert(hakios_nas_apply(&state,buf,sizeof served)==-1 && !memcmp(&copy,&state,sizeof state));
    memcpy(buf,served,sizeof served);buf[12]=1;
    assert(hakios_nas_apply(&state,buf,sizeof served)==0 && !memcmp(&copy,&state,sizeof state));
    assert(hakios_nas_apply(&state,disconnected,sizeof disconnected)==1);
    assert(!state.registered && !state.operator_name[0] && !state.mcc && !state.mnc);
    requests=updates=0;
    struct hakios_nas_client c;
    assert(!hakios_nas_client_open(&c,&transport,changed,&c));
    assert(c.pending[0]==1 && c.pending[1]==2);
    memcpy(buf,served,sizeof served);buf[1]=2;
    received(callback_context,7,9,buf,sizeof served);
    received(callback_context,7,11,served,sizeof served);
    assert(!c.answers && !c.serving_answers && !updates && !c.state.registered);
    received(callback_context,7,9,served,sizeof served);
    received(callback_context,7,9,served,sizeof served);
    assert(c.answers==1 && c.serving_answers==1 && updates==1 && c.state.registered);
    assert(c.cs_attach==1 && c.ps_attach==1 && c.serving_radio==8 && !c.pending[0]);
    assert(c.serving_poll==1 && !hakios_nas_paired(&c));
    received(callback_context,7,9,lte_signal,sizeof lte_signal);
    assert(c.signal_answers==1 && c.answers==2 && c.state.dbm==-95 && c.state.bars==4);
    assert(hakios_nas_paired(&c));
    requests=0;assert(!hakios_nas_client_poll(&c) && c.poll==2 && !hakios_nas_paired(&c));
    received(callback_context,7,9,lte_signal,sizeof lte_signal);
    assert(!hakios_nas_paired(&c) && c.signal_answers==1);
    memcpy(buf,lte_signal,sizeof lte_signal);buf[1]=4;
    received(callback_context,7,9,buf,sizeof lte_signal);assert(!hakios_nas_paired(&c));
    memcpy(buf,served,sizeof served);buf[1]=3;
    received(callback_context,7,9,buf,sizeof served);assert(hakios_nas_paired(&c));
    c.signal_radio=5;assert(!hakios_nas_paired(&c));c.signal_radio=8;
    received(callback_context,7,9,disconnected,sizeof disconnected);
    assert(!c.state.registered && !c.state.mcc && !c.state.operator_name[0] && c.serving_answers==2);
    assert(!hakios_nas_paired(&c) && !c.serving_poll);
    server(callback_context,false,3,1,0,7,9);
    assert(!c.connected && !c.pending[0] && !c.pending[1] && !c.answers && !c.serving_answers && !c.signal_answers);
    hakios_nas_client_close(&c);
    puts("PASS NAS transactions, registration/roaming, PLMN lifecycle, LTE and malformed frames");
}
