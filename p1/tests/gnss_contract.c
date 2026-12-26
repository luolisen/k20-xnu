#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include "../src/p1-gnss.h"
int main(void) {
    struct p1_gnss_sample s={.version=1,.sequence=1,.engine=1,.valid=1,.fixes=1,
        .tech=1,.used=4,.accuracy=0x40000000,.received_us=9000000,.utc_ms=5000000};
    /* The coordinate origin and exact coordinate bounds are valid, with
     * the complete GNSS status bits, a device timestamp and uncertainty. */
    assert(p1_gnss_position(&s,5000000));
    assert(p1_gnss_live(&s,14000000));
    assert(!p1_gnss_live(&s,14000001));
    assert(!p1_gnss_live(&s,8999999));
    assert(!p1_gnss_current(0,0));
    assert(!p1_gnss_position(&s,4984999));
    assert(p1_gnss_position(&s,4985000));
    assert(!p1_gnss_position(&s,5015001));
    assert(!p1_gnss_position(&s,UINT64_MAX));
    s.lat_bits=0xc056800000000000ull;s.lon_bits=0x4066800000000000ull;
    assert(p1_gnss_position(&s,5000000));
#define REJECT(field,value) do { struct p1_gnss_sample bad=s;bad.field=(value);assert(!p1_gnss_position(&bad,s.utc_ms)); } while(0)
    REJECT(version,2);REJECT(sequence,0);REJECT(used,0);REJECT(engine,2);
    REJECT(tech,2);REJECT(tech,0x11);REJECT(tech,0x21);REJECT(tech,0x801);
    REJECT(status,1);REJECT(status,3);REJECT(valid,0);REJECT(fixes,0);
    REJECT(accuracy,0);REJECT(accuracy,0x7f800000);REJECT(accuracy,0x7fffffff);REJECT(accuracy,0xbf000000);
    REJECT(lat_bits,s.lat_bits+1);REJECT(lon_bits,s.lon_bits+1);
    REJECT(lat_bits,0x7ff0000000000000ull);REJECT(lon_bits,0xfff0000000000000ull);
    p1_gnss_clear_fix(&s);
    assert(!s.valid&&!s.lat_bits&&!s.lon_bits&&!s.accuracy&&!s.utc_ms&&s.fixes==1&&s.sequence==1);
    assert(!p1_gnss_position(&s,5000000));
    return 0;
}
