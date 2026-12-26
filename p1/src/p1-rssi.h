/* ABI of the 20F66 IO80211 link-quality event, checked by wifi_event.py.
 * The counters here are the en0 data frames passed to/from the driver.
 * No estimates for noise, CCA, retry counts, per-chain levels or rates. */
#ifndef P1_RSSI_H
#define P1_RSSI_H
#define P1_RSSI_EVENT 39u
struct p1_rssi_message {
    uint8_t valid, pad[3];
    int32_t dbm;
    uint8_t optional[20];
    uint32_t tx_frames, rx_retries, rx_frames;
    uint8_t other[140];
};
_Static_assert(sizeof(struct p1_rssi_message)==180 &&
    __builtin_offsetof(struct p1_rssi_message,dbm)==4 &&
    __builtin_offsetof(struct p1_rssi_message,tx_frames)==28 &&
    __builtin_offsetof(struct p1_rssi_message,rx_frames)==36,"20F66 link quality");

/* Epoch changes on each link notification, including reconnect to the
 * same BSSID. Ignore samples from a previous epoch or an invalid radio.
 * Callers advance last only after kev_post_msg succeeds. */
struct p1_rssi_session {
    uint64_t epoch;
    int32_t last;
    bool active;
};
static inline void p1_rssi_link(struct p1_rssi_session *s,bool active)
{
    s->epoch++;
    s->active=active;
    s->last=0;
}
static inline bool p1_rssi_prepare(const struct p1_rssi_session *s,uint64_t epoch,
    bool joined,int32_t dbm,uint64_t tx,uint64_t rx,struct p1_rssi_message *msg)
{
    /* lx_80211 reports signed bytes. Its initial low sentinel is -128,
     * and boundary_state treats a zero signal as missing. */
    if(!s->active || s->epoch!=epoch || !joined || dbm>=0 || dbm<=-128 || dbm==s->last)
        return false;
    *msg=(struct p1_rssi_message){.valid=1,.dbm=dbm,
        .tx_frames=(uint32_t)tx,.rx_frames=(uint32_t)rx};
    return true;
}
#endif
