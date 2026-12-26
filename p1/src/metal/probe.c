/* Dedicated user client. The original FD640 desktop stays active. */
#include <string.h>
#define main upstream_m2vtest
#include "m2vtest.c"
#undef main

extern int p1_qc_recipes(const char *,const char *,const char *);
static unsigned progress, invalid;
static void record_step(uint32_t marker)
{
    static const uint32_t sequence[]={0x6501,0x6502,0x6503,0x6504,0x6505,0x650f};
    if (progress>=sizeof(sequence)/sizeof(*sequence) || marker!=sequence[progress]) invalid++;
    progress++;
}

int main(int argc,char **argv)
{
    if (setenv("TU_DARWIN_SERVICE","NativeAdrenoGpuPublished",1) ||
        setenv("TU_DARWIN_OPEN_TYPE","0",1) || setenv("NMB_LIST","1",1)) return 70;
#ifdef P1_REUSE_GPU
    if (argc==3 && !strcmp(argv[1],"interop")) {
        extern int p1_cross_main(int,char **);
        return p1_cross_main(argc-1,argv+1);
    }
#endif
    if (argc!=4) return 70;
    printf("P1metal: dedicated=1 type=0\n");
    fflush(stdout);
    int first=upstream_m2vtest(argc,argv);
    if (first) return first;
    /* Repeat the same three GPU readbacks across fresh devices and
     * command queues. Keep a shared shader cache. Do not print test data.
     * No test timeout or scheduled return is installed on the OS. */
    unsigned passed=0;
    for (unsigned j=1;j<=12;j++) {
        struct NmbSelftest out={0};
        progress=invalid=0;
        double begin=now();
        uint32_t result=nmb_selftest(argv[1],argv[2],NULL,0,record_step,&out);
        double elapsed=now()-begin;
        unsigned good=!result && !out.stage && !out.compute_bad && !out.render_bad &&
            !out.import_bad && !out.qc_functions && progress==6 && !invalid;
        printf("P1gpu: pass=%u ok=%u result=%u stage=%u steps=%u invalid=%u compute=%u render=%u import=%u us=%llu\n",
            j,good,result,out.stage,progress,invalid,out.compute_bad,out.render_bad,out.import_bad,
            (unsigned long long)(elapsed*1000000.0+.5));
        fflush(stdout);
        if (!good) break;
        passed++;
        usleep(100000);
    }
    printf("P1gpu: completed=%u requested=12\n",passed);
    fflush(stdout);
    if (passed!=12) return 2;
    int code=p1_qc_recipes(argv[1],argv[2],argv[3]);
#ifdef P1_NATIVE_SURFACES
    extern int p1_surface_api(const char *,const char *);
    int surface=p1_surface_api(argv[1],argv[2]);
    if(!code)code=surface;
#endif
    return code;
}
