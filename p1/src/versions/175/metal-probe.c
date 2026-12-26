/* Select the dedicated user client published by the isolated V24 kernel.
 * The main display accelerator exposes only the original P1 desktop ABI. */
#define main upstream_m2vtest
#include "m2vtest.c"
#undef main

int main(int argc,char **argv)
{
    if (setenv("TU_DARWIN_SERVICE","NativeAdrenoGpuPublished",1) ||
        setenv("TU_DARWIN_OPEN_TYPE","0",1)) return 70;
    printf("P1metal: dedicated=1 type=0\n");
    fflush(stdout);
    return upstream_m2vtest(argc,argv);
}
