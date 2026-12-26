/* Minimal host types for the actual XNU boot-option and station-width functions.
 * No device I/O. The included source is extracted from the patched tree. */
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <assert.h>
enum { NL80211_BAND_2GHZ, NL80211_BAND_5GHZ, NUM_NL80211_BANDS };
enum { NL80211_CHAN_WIDTH_20=20, NL80211_CHAN_WIDTH_40=40, NL80211_CHAN_WIDTH_80=80 };
enum { IEEE80211_CHAN_DISABLED=1, IEEE80211_CHAN_NO_HT40PLUS=2, IEEE80211_CHAN_NO_HT40MINUS=4,
       IEEE80211_CHAN_NO_80MHZ=8, IEEE80211_HT_CAP_SUP_WIDTH_20_40=2 };
struct linuxkpi_ieee80211_channel { unsigned band, center_freq, flags; };
struct cfg80211_chan_def { struct linuxkpi_ieee80211_channel *chan; unsigned width, center_freq1; };
struct ieee80211_supported_band {
    int n_channels;
    struct linuxkpi_ieee80211_channel *channels;
    struct { bool ht_supported; unsigned cap; } ht_cap;
    struct { bool vht_supported; } vht_cap;
};
struct wiphy { struct ieee80211_supported_band *bands[NUM_NL80211_BANDS]; };
struct lx_target { uint8_t elements[29]; unsigned elements_length; };
struct lx_radio { struct wiphy *wiphy; struct lx_target target; unsigned width; };
static bool whole=true, quiet, board;
static int wide=-1, pin=-1;
static bool hakios_is_raphael(void) { return board; }
static bool PE_parse_boot_argn(const char *name, uint32_t *v, unsigned size)
{
    assert(size==4);
    int arg=!strcmp(name,"wifi_24_ht20")?pin:!strcmp(name,"wifi_wide")?wide:-1;
    if (arg<0) return false;
    *v=(uint32_t)arg;
    return true;
}
#define lx_os_option hakios_wifi_option
#include "methods.inc"

static unsigned tests;
static void verify(struct lx_radio *r, struct linuxkpi_ieee80211_channel *p, unsigned width, unsigned center)
{
    struct cfg80211_chan_def def={0};
    r->width=0;
    station_width(r,p,&def);
    assert(def.chan==p && def.width==width && r->width==width && def.center_freq1==center);
    ++tests;
}

int main(void)
{
    struct linuxkpi_ieee80211_channel low[13],high[4];
    for (unsigned i=0;i<13;i++) low[i]=(struct linuxkpi_ieee80211_channel){0,2412+i*5,0};
    for (unsigned i=0;i<4;i++) high[i]=(struct linuxkpi_ieee80211_channel){1,5180+i*20,0};
    struct ieee80211_supported_band a={13,low,{true,2},{false}}, b={4,high,{true,2},{true}};
    struct wiphy w={.bands={&a,&b}};
    struct lx_radio r={.wiphy=&w};
    uint8_t *ie=r.target.elements;
    ie[0]=61; ie[1]=22; ie[24]=192; ie[25]=3; ie[26]=1; ie[27]=42;
    for (int mode=0;mode<2;mode++) for (wide=-1;wide<=1;wide++) for (pin=-1;pin<=1;pin++) {
        board=mode!=0;
        for (int i=0;i<13;i++) for (unsigned info=0;info<8;info++) {
            ie[2]=(uint8_t)(1+i); ie[3]=(uint8_t)info;
            r.target.elements_length=29;
            bool above=info==5 && i+4<13, below=info==7 && i>=4;
            bool use40=wide!=0 && !(pin==1 || (pin<0 && board)) && (above || below);
            verify(&r,low+i,use40?40:20,low[i].center_freq+(use40?(above?10:-10):0));
            low[i].flags=IEEE80211_CHAN_NO_HT40PLUS|IEEE80211_CHAN_NO_HT40MINUS;
            verify(&r,low+i,20,low[i].center_freq);
            low[i].flags=0;
        }
        for (int i=0;i<4;i++) {
            ie[2]=(uint8_t)(36+4*i); ie[3]=(uint8_t)(i%2?7:5);
            r.target.elements_length=29;
            verify(&r,high+i,wide==0?20:80,wide==0?high[i].center_freq:5210);
            unsigned center40=high[i].center_freq+(i%2?-10:10);
            high[0].flags=IEEE80211_CHAN_NO_80MHZ;
            verify(&r,high+i,wide==0?20:40,wide==0?high[i].center_freq:center40);
            high[0].flags=0;
            for (unsigned n=0;n<29;n++) {
                r.target.elements_length=n;
                bool use40=n>=24 && wide!=0;
                verify(&r,high+i,use40?40:20,use40?center40:high[i].center_freq);
            }
        }
    }
    board=true; wide=pin=-1;
    ie[2]=11; ie[3]=7; r.target.elements_length=24;
    verify(&r,low+10,20,2462);
    pin=0; verify(&r,low+10,40,2452);
    low[6].flags=IEEE80211_CHAN_DISABLED; verify(&r,low+10,20,2462);
    printf("%u\n",tests);
}
