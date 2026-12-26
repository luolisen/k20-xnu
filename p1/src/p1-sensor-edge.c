/* Build the established transport twice, with distinct translation-unit
 * storage for SMEM, SMP2P, GLINK queues and callbacks, QRTR, PAS and workers.
 * This object publishes the sensor sysctl and three lifecycle calls only.
 * The normal object is the sole owner of APR, sound and the input session. */
#define P1_SENSOR_INSTANCE 1
#include "hakios.adsp.c"

static LCK_MTX_DECLARE(p1_sensor_start_lock,&adsp_lock_group);
static bool p1_sensor_requested;
bool
p1_sensor_configure(uint32_t mode)
{
    if (!mode || mode!=p1_slpi_mode() || !p1_slpi_allowed() || p1_sensor_requested) {
        tell("P1slpi: rejected profile\n");
        return false;
    }
    p1_sensor_requested=true;
    p1_ssc.enabled=mode>=3;
    p1_rpc_enabled=mode>=4;
    p1_files_enabled=mode>=5;
    p1_motion_enabled=mode>=6;
    p1_fusion_enabled=mode>=7;
    p1_compass_enabled=mode>=8;
    p1_paired=mode>=9;
    p1_continuous=mode>=10;
    p1_store_motion=mode==11 || mode==12;
    if (!p1_paired) p1_slpi_survey_start();
    return p1_paired;
}

/* Called once the audio stream and its exact route have been established.
 * No hardware is touched here. The worker rechecks under the SMMU lock. */
void
p1_sensor_audio_ready(bool mapped,uint32_t slot,uint32_t cb)
{
    if (!p1_paired) return;
    lck_mtx_lock(&p1_sensor_start_lock);
    if (!p1_slpi_cancel && !p1_pair_ready && mapped && slot<256 && cb<256) {
        p1_audio_match=slot;p1_audio_context=cb;p1_pair_ready=true;
        tell("P1pair: attached=1 audio_slot=%u audio_cb=%u\n",slot,cb);
        p1_slpi_survey_start();
    } else tell("P1pair: attached=0 audio_slot=0 audio_cb=0\n");
    lck_mtx_unlock(&p1_sensor_start_lock);
}

void
p1_sensor_stop_edge(bool emergency)
{
    if (!p1_sensor_requested) return;
    if (emergency) {
        p1_slpi_cancel=true;leaving=true;
        if (dsp_started) (void)p1_slpi_shutdown();
        return;
    }
    lck_mtx_lock(&p1_sensor_start_lock);
    /* Compete for PREPARING before looking for a service to drain.
     * If the worker won this race, SERVING is now visible. */
    if (p1_continuous)
        (void)os_atomic_cmpxchg(&p1_service_phase,P1_PREPARING,P1_CANCELLED,acq_rel);
    bool drain=p1_continuous &&
        os_atomic_cmpxchg(&p1_service_phase,P1_SERVING,P1_DRAINING,acq_rel);
    if (!drain) p1_slpi_cancel=true;
    lck_mtx_unlock(&p1_sensor_start_lock);
    if (drain) {
        uint64_t start=now_us();
        while (os_atomic_load(&p1_service_phase,acquire)!=P1_DRAINED && now_us()-start<2000000)
            sleep_ms(2);
        if (os_atomic_load(&p1_service_phase,acquire)!=P1_DRAINED) p1_slpi_cancel=true;
    }
    lck_mtx_lock(&dsp_lock);
    p1_slpi_cancel=true;
    if (dsp_started) (void)p1_slpi_shutdown();
    if (p1_paired)
        tell("P1pair: joined=%u active=%u link=%u held=%u\n",(unsigned)p1_pair_ready,
             (unsigned)dsp_started,(unsigned)link_runs,(unsigned)(p1_slpi_power||p1_slpi_signalled||p1_sd.retained));
    lck_mtx_unlock(&dsp_lock);
}
