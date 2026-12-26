#define P1_WCD_TEST
#define main test_all_slim
#include "slim.c"
#undef main
int main(void) {
    wc_case(WC_GOOD,0,TV11);
    unsigned n=wc.idx;
    puts(trace);
    for(unsigned issue=WC_NACK;issue<=WC_BAD_FRAME;++issue)
        for(unsigned at=1;at<=n;++at)wc_case(issue,at,TV11);
    for(unsigned i=WC_WRONG_PAGE;i<=WC_DIRTY;++i)wc_case(i,i==WC_BUDGET?2:0,TV11);
    for(int i=TV10;i<LASTTV;++i)if(i!=TV11)wc_case(WC_GOOD,0,i);
    printf("%u element faults, 23 discovery exclusions, split events and clock rollback passed\n",4*n);
    return 0;
}
