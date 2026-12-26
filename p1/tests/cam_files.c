#define P1_ASSETS_TEST 1
#include "../src/cam-files.c"
#include <assert.h>
int main(int argc,char **argv) {
    assert(argc==2 || (argc==3 && (!strcmp(argv[2],"formats") || !strcmp(argv[2],"boxes") || !strcmp(argv[2],"tracks"))));
    struct report r;observe(argv[1],&r);
    if (argc==3 && !strcmp(argv[2],"tracks")) {
        printf("%u %llu %u %llu %llu %u\n",r.has_video,(unsigned long long)r.video_samples,
            r.has_audio,(unsigned long long)r.audio_samples,r.movies==1?(unsigned long long)r.raw_duration:0ULL,
            r.movies==1?r.raw_scale:0);
        return 0;
    }
    if (argc==3 && !strcmp(argv[2],"boxes")) {
        printf("%u %u %u %u %u\n",r.parsed,r.ftyp,r.moov,r.mdat,r.changed);
        return 0;
    }
    if (argc==3) {
        printf("%u %u %u %u %u %u\n",r.jpeg,r.heic,r.avc,r.hevc,r.matrix,r.reflected);
        return 0;
    }
    printf("%u %u %llu %u %llu %u %u %u %llu %u %u %u\n",r.dirs,r.photos,
        (unsigned long long)r.photo_bytes,r.movies,(unsigned long long)r.movie_bytes,
        r.video_index,r.audio_index,r.frames,(unsigned long long)r.ms,r.zero,r.bad,r.unavailable);
    return 0;
}
