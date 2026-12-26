/* Accept only the volume selected by data-check and boot packaging.
 * Validate parsed fields once each so an earlier/later duplicate cannot win. */
#include <stdint.h>
#include <stdio.h>
#include <string.h>
static int p1_name_profile(char *args, uint64_t blocks) {
    if (blocks < (8ull << 18) || blocks >= (1ull << 32) || (blocks & 255)) return 0;
    char size[48];
    snprintf(size,sizeof(size),"p1_sectors=%llu",(unsigned long long)blocks);
    const char *keys[]={"ufs_write","var_hfs","p1_sectors","p1_md","p1_bus","p1_inline","p1_gen","ufs","p1_rmtfs"};
    const char *values[]={"ufs_write=0","var_hfs=ufs_darwin_data",size,NULL,NULL,"p1_inline=1","p1_gen=0","ufs=2","p1_rmtfs=1"};
    unsigned mask=0;
    int bus=0,md=-1;
    char *save=NULL;
    for (char *p=strtok_r(args," ",&save);p;p=strtok_r(NULL," ",&save)) {
        if (!strncmp(p,"ufs_native",10) || !strncmp(p,"p1_cut",6) || !strncmp(p,"loader_return",13))return 0;
        for (unsigned i=0;i<sizeof(keys)/sizeof(*keys);i++) {
            size_t n=strlen(keys[i]);
            if(strncmp(p,keys[i],n) || (p[n] && p[n]!='='))continue;
            if(mask&(1u<<i))return 0;
            mask|=1u<<i;
            if (i==3)md=!strcmp(p,"p1_md=1")?1:(!strcmp(p,"p1_md=0")?0:-1);
            else if(i==4)bus=!strcmp(p,"p1_bus=2")?2:(!strcmp(p,"p1_bus=3")?3:0);
            else if(strcmp(values[i],p))return 0;
        }
    }
    if(bus==2 && md==1 && mask==0x1ff)return 2;
    if(bus==3 && md==0 && mask==(0x1ffu & ~((1u<<5)|(1u<<6))))return 3;
    return 0;
}
