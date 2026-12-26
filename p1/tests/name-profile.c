#include "name-profile.h"
#include <assert.h>
#define N 120755968ull
#define BASE "ufs=2 ufs_write=0 p1_rmtfs=1 p1_sectors=120755968 var_hfs=ufs_darwin_data "
#define STORE BASE "p1_md=0 p1_bus=3"
#define RAM BASE "p1_md=1 p1_gen=0 p1_bus=2 p1_inline=1"
static int test(const char *raw,uint64_t n){
    char buf[1024];assert(strlen(raw)<sizeof(buf));strcpy(buf,raw);
    return p1_name_profile(buf,n);
}
int main(void){
    assert(test(STORE,N)==3 && test(RAM,N)==2 && test("quiet " STORE " ",N)==3);
    assert(!test(STORE,N+256) && !test(RAM,N-1) && !test(RAM,0));
    const char *bad[]={BASE,BASE "p1_md=1 p1_bus=3",BASE "p1_md=0 p1_bus=4",STORE " p1_inline=1",
      STORE " p1_gen=0",STORE " ufs_write=1",STORE " ufs_write=0",STORE " p1_bus=3",
      STORE " ufs_native=1",RAM " p1_cut=1",RAM " p1_gen=1",RAM " p1_md=0",
      RAM " var_hfs=md2",RAM " p1_bus=3",BASE "p1_md=1 p1_bus=2",STORE " loader_return_after=90",
      BASE "p1_md=0 p1_bus=30",BASE "p1_md=0 p1_bus",BASE "p1_md=0 p1_bus=3x", ""};
    for(unsigned i=0;i<sizeof(bad)/sizeof(*bad);i++)assert(!test(bad[i],N));
    return 0;
}
