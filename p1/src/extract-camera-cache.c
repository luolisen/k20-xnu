#include <dlfcn.h>
#include <stdio.h>
typedef int (*extractor)(const char *,const char *,void (^)(unsigned, unsigned));
int main(int argc,char **argv) {
    if(argc!=3)return 2;
    void *lib=dlopen("/usr/lib/dsc_extractor.bundle",RTLD_NOW|RTLD_LOCAL);
    if(!lib){fprintf(stderr,"%s\n",dlerror());return 3;}
    extractor run=(extractor)dlsym(lib,"dyld_shared_cache_extract_dylibs_progress");
    if(!run)return 4;
    return run(argv[1],argv[2],^(unsigned n,unsigned total) {
        if(!(n%500))fprintf(stderr,"%u of %u\n",n,total);
    });
}
