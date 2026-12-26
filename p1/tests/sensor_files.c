/* Real, privately staged registry, simulated client. Never print contents. */
#include <stdint.h>
#include <assert.h>
#include <stdbool.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include "p1-sfile.h"
static struct p1_sfiles fs;
static uint8_t msg[256];static unsigned pos,n;
static void start(void) {memset(msg,0,sizeof(msg));pos=n=0;}
static void part(const void *p,unsigned len) {
    assert(pos<=252);memcpy(msg+pos,&len,4);pos+=4;
    if (len) {pos=(pos+7)&~7u;assert(pos+len<=256);memcpy(msg+pos,p,len);pos+=len;}
    n++;
}
static void strarg(const char *s) {part(s,(unsigned)strlen(s)+1);}
static int32_t sendrpc(unsigned h,unsigned m,unsigned count) {
    uint32_t sc=(m<<24)|(n<<16)|(count<<8);
    return p1_sf_serve(&fs,h,sc,msg,pos);
}
static int32_t ctl(const char *name) {
    start();uint32_t in[]={(uint32_t)strlen(name)+1,256};
    part(in,8);strarg(name);uint32_t out[]={8,256};memcpy(msg+pos,out,8);pos+=8;
    return sendrpc(0,0,2);
}
static int32_t openfile(const char *name,const char *mode) {
    start();
    const char *env="ADSP_LIBRARY_PATH",*delim=";";
    uint32_t in[]={(uint32_t)strlen(env)+1,2,(uint32_t)strlen(name)+1,(uint32_t)strlen(mode)+1};
    part(in,16);strarg(env);strarg(delim);strarg(name);strarg(mode);
    return sendrpc(1,19,1);
}
static int32_t pathcall(unsigned method,const char *name,unsigned outputs) {
    start();uint32_t in[]={31,(uint32_t)strlen(name)+1};
    if (method==31) part(in,8);else part(in+1,4);
    strarg(name);return sendrpc(1,method,outputs);
}
static int32_t readfile(uint32_t fd,uint32_t size) {
    start();uint32_t in[]={fd,size};part(in,8);return sendrpc(1,4,2);
}
static int32_t closefile(uint32_t fd) {start();part(&fd,4);return sendrpc(1,3,0);}
static int32_t seekfile(uint32_t fd,int32_t off,uint32_t whence) {
    start();uint32_t in[]={fd,(uint32_t)off,whence};part(in,12);return sendrpc(1,9,0);
}
static void archive(uint8_t *p,unsigned bytes) {
    assert(p1_reg_parse(&fs.reg,p,bytes));
    for(unsigned i=0;i<24;i++) assert(!p1_reg_parse(&fs.reg,p,i));
    const unsigned edits[]={0,8,12,16,20,24,28,32,36,40,168,bytes-1};
    for(unsigned i=0;i<sizeof(edits)/sizeof(edits[0]);i++) {
        unsigned at=edits[i];p[at]^=0xff;
        if (at>=24 && at+1<bytes) p1_sle(p+16,p1_slpi_crc(p+24,bytes-24),4);
        assert(!p1_reg_parse(&fs.reg,p,bytes) && !fs.reg.count);
        p[at]^=0xff;p1_sle(p+16,p1_slpi_crc(p+24,bytes-24),4);
    }
    assert(p1_reg_parse(&fs.reg,p,bytes));
    uint32_t hw[]={15,339,0x20002,40,123456,0};
    for(unsigned i=0;i<4;i++) {
        unsigned saved=hw[i];hw[i]=0;assert(!p1_reg_soc(&fs.reg,hw));hw[i]=saved;
    }
    assert(p1_reg_soc(&fs.reg,hw) && fs.reg.count==210);
}
static void service(void) {
    const char *prefix[]={"","/mnt/vendor/persist/sensors/registry/registry","/system/vendor/etc/sensors/config",
        "/vendor/etc/sensors","/persist/sensors/registry","/sys/devices/soc0"};
    assert(ctl("apps_mem")==-5 && !fs.interface);
    assert(!ctl("apps_std") && pos==41 && p1_s32(fs.reply+8)==1 && p1_s32(fs.reply+12)==0);
    for(unsigned i=0;i<fs.reg.count;i++) {
        const struct p1_reg_entry *e=fs.reg.rows+i;
        char path[220];snprintf(path,sizeof(path),"%s/%s",prefix[e->group],e->name);
        assert(!pathcall(31,path,1) && p1_s64(fs.reply+48)==e->size);
        assert(!openfile(path,"rb"));
        uint32_t fd=p1_s32(fs.reply+8);
        assert(fd>0 && !readfile(fd,e->size+7));
        assert(p1_s32(fs.reply+8)==e->size && p1_s32(fs.reply+12)==1);
        assert(!memcmp(fs.reply+24,e->data,e->size));
        for(unsigned j=e->size;j<e->size+7;j++) assert(!fs.reply[24+j]);
        assert(!seekfile(fd,0,0) && !seekfile(fd,0,2));
        if (e->size) assert(!seekfile(fd,-1,1) && !readfile(fd,1) && fs.reply[24]==e->data[e->size-1]);
        assert(seekfile(fd,1,2)==1 && seekfile(fd,0,3)==14);
        assert(!closefile(fd) && closefile(fd)==14 && readfile(fd,1)==14);
    }
    assert(fs.files==210 && fs.closed==210 && fs.stats==210);
    for(unsigned group=1;group<=5;group++) {
        assert(!pathcall(26,prefix[group],1));
        uint64_t token=p1_s64(fs.reply+8);unsigned count=0;
        for(;;) {
            start();part(&token,8);assert(!sendrpc(1,28,1));
            assert(p1_s32(fs.reply)==264);
            if (p1_s32(fs.reply+268)) break;
            assert(fs.reply[12] && ++count<=210);
        }
        assert(count==fs.accessed[group]);
        start();part(&token,8);assert(!sendrpc(1,27,0) && sendrpc(1,27,0)==14);
    }
    const char *bad[]={"","/","/mnt/vendor/persist/sensors/registry/registry/..",
        "/persist/sensors/registry/registry/../x","//vendor/etc/sensors/sns_reg_config",
        "/sys/devices/soc0/serial_number","/persist/sensors/registry/registry/a/../../b",
        "/vendor/etc/sensors/config/.","/sys/devices/soc0/soc_id/","/var/mobile","/dev/mem","/vendor/etc/sensors/../../private"};
    for(unsigned i=0;i<sizeof(bad)/sizeof(bad[0]);i++) assert(openfile(bad[i],"r"));
    const char *good="/vendor/etc/sensors/sns_reg_config";
    for(unsigned i=0;i<6;i++) assert(openfile(good,(const char*[]){"w","a","r+","rb+","rw",""}[i]));
    assert(!openfile(good,"r"));
    uint32_t fd=p1_s32(fs.reply+8);
    assert(readfile(fd,61441)==P1_SF_SHORT && !readfile(fd,61440) && fs.length==61464);
    assert(closefile(fd)==0);
    assert(!ctl("apps_std"));
    for(unsigned len=0;len<33;len++) assert(p1_sf_serve(&fs,0,0x20200,msg,len)==P1_SF_BAD);
    unsigned seed=17;
    for (unsigned i=0;i<65536;i++) {
        for (unsigned j=0;j<sizeof(msg);j++) {seed=1664525*seed+1013904223;msg[j]=(uint8_t)(seed>>24);}
        struct p1_sf_buf parts[5]={0};
        (void)p1_sf_decode(parts,i%6,i%3,msg,(seed>>16)%258);
    }
}
int main(int argc,char **argv) {
    assert(argc==2);FILE *file=fopen(argv[1],"rb");assert(file);
    assert(fseek(file,0,SEEK_END)==0);
    long size=ftell(file);assert(size>1024 && size<600000);rewind(file);
    uint8_t *data=malloc((size_t)size);assert(data && fread(data,1,(size_t)size,file)==(size_t)size);
    fclose(file);archive(data,(unsigned)size);service();
    free(data);puts("204 archive entries, 6 synthetic hardware attributes, 5 directories and 65536 malformed envelopes checked");
}
