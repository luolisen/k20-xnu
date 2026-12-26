/* The existing WLAN/MPSS QRTR thread owns this client. Only active in
 * explicitly requested RAM runs. Never print coordinates, NMEA or a raw TLV. */
#include "p1-loc-wire.h"
struct p1_loc_band_stats {
    unsigned n,entries,good,code,edge,ms,peak10,agc_n,bp_n;
    int32_t agc_lo,agc_hi,bp_lo,bp_hi;
};
/* Several measurement indications can describe a single constellation in
 * one epoch. Keep omitted signal fields distinct from an explicit zero. */
struct p1_loc_rf_channel {
    uint64_t mask;
    unsigned system,blocks,entries,fresh,code,edge,ms,peak10;
    unsigned bp_count,state[4];
    int32_t bp_min,bp_max;
    bool tagged;
};
enum p1_loc_phase { LOC_OFF,LOC_WAIT,LOC_REGISTER,LOC_CHECK,LOC_AUTO,LOC_CONFIRM,LOC_RTC,
    LOC_ORIGIN,LOC_VALIDITY,LOC_SYSTEMS,LOC_TRANSFER,LOC_RECHECK,LOC_SUBSCRIBE,LOC_FIELDS,LOC_MESSAGES,LOC_LAUNCH,LOC_TRACK,LOC_HALT,LOC_UNSUBSCRIBE,LOC_CLEAR,LOC_DONE };
static struct {
    struct hakios_qrtr_port *port;
    uint32_t node,remote;
    uint64_t deadline,expiry,utc;
    enum p1_loc_phase phase;
    unsigned last_view,last_track,last_signal,last_search;
    unsigned reports,lists,fixes,errors,active,started,stopped,registered,cleared,ignored;
    unsigned best,signal,tracked,engine,status,searched,extended,long_nmea;
    uint16_t tx,pending;
    unsigned policy,empty,nmea,gsv,sky,setup_ack,setup_ind,setup_status,mode_ok,time_ok;
    unsigned setup_value,bad_lines,epochs,gga,qualified,gga_used,snr,cn_valid,flags;
    unsigned measurement,meas_sv,meas_tracked,meas_fresh,meas_signal,meas_best,meas_excluded;
    unsigned meas_systems,meas_clock,meas_metrics;
    unsigned eph,alm,sv_systems,track_systems,track_lists,signal_lists;
    struct p1_loc_cycle cycle;
    struct p1_loc_capabilities capability;
    struct p1_loc_band_stats system[8];
    struct p1_loc_rf_channel channels[16];
    unsigned n_channels,overflow;
    const uint8_t *orbit;
    unsigned orbit_size,orbit_number,orbit_ack,orbit_limit,orbit_chunk,orbit_completed;
    uint64_t orbit_mask;
    bool orbit_match,orbit_need,orbit_enabled,query_m1,use_m1;
    bool query_criteria,query_power;
    uint8_t frame[P1_LOC_XTRA_OVERHEAD+P1_LOC_PART_BYTES];
    bool checked,closing,listen,subscribed;
} p1_loc;
static void p1_loc_band_record(const struct p1_loc_event *e) {
    unsigned i=0;
    for (;i<p1_loc.n_channels;i++) {
        const struct p1_loc_rf_channel *x=&p1_loc.channels[i];
        if (x->system==e->constellation && x->tagged==e->has_signal_type && x->mask==e->signal_type) break;
    }
    if (i>=sizeof(p1_loc.channels)/sizeof(p1_loc.channels[0])) {p1_loc.overflow++;return;}
    struct p1_loc_rf_channel *x=&p1_loc.channels[i];
    if (i==p1_loc.n_channels) {
        x->system=e->constellation;x->tagged=e->has_signal_type;x->mask=e->signal_type;
        p1_loc.n_channels++;
    }
    x->blocks++;x->entries+=e->observations;x->fresh+=e->fresh;x->code+=e->code;
    x->edge+=e->edge;x->ms+=e->ms_known;
    if (e->cn10>x->peak10)x->peak10=e->cn10;
    if (e->has_agc_state)x->state[e->agc_state<3?e->agc_state:3]++;
    if (e->metrics && p1_loc_metric_ok(e->bp100)) {
        if (!x->bp_count || e->bp100<x->bp_min)x->bp_min=e->bp100;
        if (!x->bp_count || e->bp100>x->bp_max)x->bp_max=e->bp100;
        x->bp_count++;
    }
}
#if P1_LOC_PRIVATE_READER
#include "p1-gnss.inc"
#endif
static void p1_loc_orbit_plan(bool systems) {
    clock_sec_t seconds=0;clock_usec_t us=0;
    uint64_t size=0;
    clock_get_calendar_microtime(&seconds,&us);
    const uint8_t *file=hakios_image_file("fw","p1-orbits.bin",&size,NULL);
    unsigned bytes=p1_loc_orbits(file,size,seconds);
    bool fits=bytes && (!p1_loc.orbit_limit || bytes<=p1_loc.orbit_limit) &&
        (!p1_loc.orbit_chunk || p1_loc.orbit_chunk>=P1_LOC_PART_BYTES);
    bool use=systems && p1_loc.time_ok && p1_loc.orbit_match && p1_loc.orbit_need && fits;
    printf("P1loc: xtra_plan=%u source=%u needed=%u bytes=%u parts=%u fits=%u\n",
        (unsigned)use,(unsigned)p1_loc.orbit_match,(unsigned)p1_loc.orbit_need,bytes,
        (bytes+1023)/1024,(unsigned)fits);
    if (use) {
        p1_loc.orbit=file+24;p1_loc.orbit_size=bytes;
        p1_loc.orbit_number=1;p1_loc.phase=LOC_TRANSFER;
    }
}
static void p1_loc_readback(uint16_t msg,unsigned status) {
    const struct p1_loc_capabilities *c=&p1_loc.capability;
    if (msg==P1_LOC_CRITERIA) {
        printf("P1loc: criteria_status=%u fields=%u accuracy=%u intermediate=%u interval=%u timeout_ms=%u power=%u between=%u\n",
               status,c->criteria,c->accuracy,c->intermediate,c->interval,c->timeout,c->power,c->between);
    } else if (msg==P1_LOC_GET_LPM) {
        // The receiver's low power setting is separate from the modem's
        // DMS operating mode. An omitted optional field means unknown.
        printf("P1loc: power_status=%u present=%u lpm=%u\n",status,
            (unsigned)c->lpm_present,(unsigned)c->lpm);
    } else if (msg==P1_LOC_ORIGIN) {
        p1_loc.orbit_match=!status && p1_loc_modem_urls(c);
        p1_loc.orbit_limit=c->max_file;p1_loc.orbit_chunk=c->chunk;
        printf("P1loc: origin=%u limit=%u chunk=%u servers=%u https=%u provider=%u format=%u\n",
            status,c->max_file,c->chunk,c->servers,c->https,c->provider,c->format);
        if (P1_LOC_VENDOR_ORIGINS)
            printf("P1loc: vendor_hosts=%u vendor_urls=%u\n",c->board_domains,c->board_urls);
        p1_loc.phase=LOC_VALIDITY;
    } else if (msg==P1_LOC_VALIDITY) {
        clock_sec_t seconds=0;clock_usec_t us=0;
        clock_get_calendar_microtime(&seconds,&us);
        uint64_t life=(uint64_t)c->hours*3600;
        bool current=!status && c->since && seconds>=c->since && seconds-c->since<life;
        if (p1_loc.phase==LOC_RECHECK) {
            printf("P1loc: xtra_validity=%u start_present=%u hours=%u current=%u\n",
                status,(unsigned)(c->since!=0),(unsigned)c->hours,(unsigned)current);
            p1_loc.phase=LOC_SUBSCRIBE;return;
        }
        p1_loc.orbit_need=!status && !current;
        printf("P1loc: validity=%u start_present=%u hours=%u current=%u\n",
            status,(unsigned)(c->since!=0),(unsigned)c->hours,(unsigned)current);
        p1_loc.phase=LOC_SYSTEMS;
    } else {
        printf("P1loc: control=%u known=%u enabled=%u unsupported=%u disabled=%u other=%u\n",
            status,c->known,c->enabled,c->unsupported,c->disabled,c->other);
        p1_loc.phase=LOC_SUBSCRIBE;
        if (p1_loc.orbit_enabled) p1_loc_orbit_plan(!status && (c->enabled&1));
    }
}
static void p1_loc_finish(void) {
    p1_gnss_revoke();
    p1_loc.phase=LOC_DONE;p1_loc.pending=0;
}
static void p1_loc_end(void) {
    p1_gnss_revoke();
    if (p1_loc.active) p1_loc.phase=LOC_HALT;
    else if (p1_loc.subscribed) p1_loc.phase=LOC_UNSUBSCRIBE;
    else if (p1_loc.registered) p1_loc.phase=LOC_CLEAR;
    else p1_loc_finish();
}
static void p1_loc_server(void *ctx,bool up,uint32_t svc,uint32_t ver,uint32_t inst,uint32_t node,uint32_t remote) {
    (void)ctx;
    if (svc!=P1_LOC_SERVICE || ver!=2 || inst || !remote || !qrtr_peer_known || node!=qrtr_peer) return;
    if (!up && p1_loc.remote==remote && p1_loc.node==node) {
        p1_loc.remote=0;p1_loc.errors++;p1_loc_finish();
    } else if (up && !p1_loc.remote && p1_loc.phase==LOC_WAIT) {
        p1_loc.node=node;p1_loc.remote=remote;
        printf("P1loc: peer=%u port=%u version=%u instance=%u\n",node,remote,ver,inst);
    }
}
static void p1_loc_recv(void *ctx,uint32_t node,uint32_t remote,const void *data,size_t n) {
    (void)ctx;
    struct p1_loc_event e;
    if (!p1_loc.port || !remote || remote!=p1_loc.remote || node!=p1_loc.node || p1_loc.phase==LOC_DONE) return;
    const uint8_t *m=data;
    if (n>=7 && m[0]==4 && p1_loc_u16(m+3)==P1_LOC_SV && !p1_loc.lists) {
        static unsigned maps=0;
        if (maps++<2) {
            size_t pos=7;
            for (unsigned i=0;i<12 && n-pos>=3;i++) {
                unsigned len=p1_loc_u16(m+pos+1);
                printf("P1loc: sv_field=%u bytes=%u index=%u\n",(unsigned)m[pos],len,i);
                if (len>n-pos-3) break;
                pos+=len+3;
            }
        }
    }
    if (n>=10 && m[0]==4 && p1_loc_u16(m+3)==P1_LOC_NMEA) {
        static unsigned first=0,long_seen=0;
        if (!first++ || (n>210 && !long_seen++)) {
            unsigned starts=0,ends=0;
            for (size_t i=10;i<n;i++) {starts+=m[i]=='$';ends+=m[i]=='*';}
            printf("P1loc: batch=%u tlv=%u length=%u starts=%u ends=%u\n",(unsigned)n,(unsigned)m[7],(unsigned)p1_loc_u16(m+8),starts,ends);
        }
    }
    if (!p1_loc_parse(data,n,&e)) {
        if (p1_loc.ignored++<5 && n>=7)
            printf("P1loc: rejected=%u kind=%u size=%u\n",(unsigned)p1_loc_u16(m+3),(unsigned)m[0],(unsigned)n);
        return;
    }
    if (p1_loc_readonly(e.message) || e.message==P1_LOC_XTRA || e.message==P1_LOC_REPORTS || e.message==P1_LOC_MODE || e.message==P1_LOC_TIME || e.message==P1_LOC_GET_LOCK || e.message==P1_LOC_GET_MODE) {
        if (p1_loc.pending!=e.message || (e.kind==2 && p1_loc.tx!=e.tx)) {p1_loc.ignored++;return;}
        if (e.kind==2) {
            p1_loc.setup_ack=1;
            if (e.error || e.result) {p1_loc.setup_ind=1;p1_loc.setup_status=0x10000u+e.error;}
        } else {
            if (e.message==P1_LOC_XTRA) {
                if (p1_loc.phase!=LOC_TRANSFER || p1_loc.setup_ind ||
                    (e.has_orbit_part && e.orbit_part!=p1_loc.orbit_number)) {
                    p1_loc.ignored++;return;
                }
                p1_loc.orbit_ack=e.orbit_part;p1_loc.orbit_mask=e.orbit_mask;
            }
            p1_loc.setup_ind=1;p1_loc.setup_status=e.status;p1_loc.setup_value=e.value;
            if (p1_loc_readonly(e.message)) p1_loc.capability=e.caps;
        }
        if (p1_loc.setup_ack && p1_loc.setup_ind) {
            unsigned ok=!p1_loc.setup_status;
            printf("P1loc: configured=%u status=%u mode=%d\n",(unsigned)e.message,p1_loc.setup_status,raphael_modem_mode);
            p1_loc.pending=0;
            if (e.message==P1_LOC_XTRA) {
                printf("P1loc: xtra_part=%u echoed=%u status=%u mask=%llu\n",p1_loc.orbit_number,
                    p1_loc.orbit_ack,p1_loc.setup_status,(unsigned long long)p1_loc.orbit_mask);
                if (ok) p1_loc.orbit_completed++;
                if (!ok || p1_loc.orbit_number>=(p1_loc.orbit_size+1023)/1024)
                    p1_loc.phase=LOC_RECHECK;
                else p1_loc.orbit_number++;
            } else if (p1_loc_readonly(e.message)) {
                p1_loc_readback(e.message,p1_loc.setup_status);
                return;
            } else if (e.message==P1_LOC_GET_LOCK || e.message==P1_LOC_GET_MODE) {
                printf("P1loc: query=%u ok=%u value=%u\n",(unsigned)e.message,ok,p1_loc.setup_value);
                if (e.message==P1_LOC_GET_LOCK) {
                    /* Respect mobile-initiated or global engine locks. */
                    p1_loc.phase=ok && (p1_loc.setup_value==1 || p1_loc.setup_value==3)?LOC_AUTO:LOC_CLEAR;
                } else {
                    p1_loc.mode_ok=ok && p1_loc.setup_value==4;
                    p1_loc.phase=p1_loc.mode_ok?LOC_RTC:LOC_CLEAR;
                }
            } else if (e.message==P1_LOC_MODE) p1_loc.phase=ok?LOC_CONFIRM:LOC_CLEAR;
            else if (e.message==P1_LOC_REPORTS) {
                if (p1_loc.phase==LOC_UNSUBSCRIBE) {
                    p1_loc.subscribed=false;p1_loc.phase=LOC_CLEAR;
                } else {
                    p1_loc.subscribed=ok;p1_loc.phase=ok && p1_loc.query_m1?LOC_FIELDS:LOC_LAUNCH;
                }
            } else {
                p1_loc.time_ok=ok;
                p1_loc.phase=!p1_loc.listen?LOC_LAUNCH:P1_LOC_QUERY_ORBITS?LOC_ORIGIN:LOC_SUBSCRIBE;
            }
            if (!ok) p1_loc.errors++;
        }
        return;
    }
    if (e.kind==2) {
        if (!p1_loc.pending || e.message!=p1_loc.pending || e.tx!=p1_loc.tx) {p1_loc.ignored++;return;}
        p1_loc.pending=0;
        bool ok=!e.result && !e.error;
        printf("P1loc: reply=%u phase=%u result=%u error=%u mode=%d\n",
            e.message,(unsigned)p1_loc.phase,(unsigned)e.result,(unsigned)e.error,raphael_modem_mode);
        if (!ok) p1_loc.errors++;
        switch(p1_loc.phase) {
            case LOC_FIELDS:
                p1_loc.use_m1=p1_loc_can_m1(&e);
                printf("P1loc: start_options=1 request_bytes=%u mask=%u m1=%u\n",
                    (unsigned)e.request_bytes,(unsigned)e.request_mask,(unsigned)p1_loc.use_m1);
                p1_loc.phase=P1_LOC_QUERY_MAP?LOC_MESSAGES:LOC_LAUNCH;break;
            case LOC_MESSAGES:
                p1_loc.query_criteria=p1_loc_advertised(&e,P1_LOC_CRITERIA);
                p1_loc.query_power=p1_loc_advertised(&e,P1_LOC_GET_LPM);
                printf("P1loc: map_bytes=%u word0=%u word1=%u word2=%u criteria=%u power=%u\n",
                       (unsigned)e.map_bytes,e.services[0],e.services[1],e.services[2],
                       (unsigned)p1_loc.query_criteria,(unsigned)p1_loc.query_power);
#if P1_LOC_BAND_STATS
                /* This optional read returned QMI_ERR_GENERAL twice despite
                 * being advertised, including after the first real epoch.
                 * The read remains available in revision 182. */
                printf("P1loc: bands=1 lpm_read=0 max_channels=16\n");
                p1_loc.query_power=false;
#endif
                p1_loc.phase=LOC_LAUNCH;break;
            case LOC_REGISTER: p1_loc.registered=ok;p1_loc.phase=ok?(p1_loc.policy==2?LOC_CHECK:LOC_LAUNCH):LOC_DONE;break;
            case LOC_LAUNCH:
                p1_loc.active=p1_loc.started=ok;if (ok) p1_loc.phase=LOC_TRACK;else p1_loc_end();break;
            case LOC_HALT:
                p1_loc.stopped=ok;p1_loc.active=0;
                if (ok && p1_loc.cycle.restart && !p1_loc.closing && raphael_modem_mode==1) {
                    p1_loc.cycle.restart=false;p1_loc.cycle.restarts++;
                    p1_loc.phase=LOC_LAUNCH;p1_loc.stopped=0;
                    printf("P1loc: restart=%u after=%u\n",p1_loc.cycle.restarts,p1_loc.reports);
                } else p1_loc_end();
                break;
            case LOC_CLEAR: p1_loc.cleared=ok;p1_loc_finish();break;
            default: p1_loc.errors++;p1_loc_finish();break;
        }
        return;
    }
    if (e.message==P1_LOC_MEAS && p1_loc.listen) {
        p1_loc_band_record(&e);
        p1_loc.measurement++;
        p1_loc.meas_sv+=e.observations;
        p1_loc.meas_tracked+=e.tracking_meas;
        p1_loc.meas_fresh+=e.fresh;
        p1_loc.meas_signal+=e.meas_signal;
        p1_loc.meas_excluded+=e.excluded;
        p1_loc.meas_clock+=e.clocks;
        p1_loc.meas_metrics+=e.metrics;
        if (e.constellation && e.constellation<=8) {
            p1_loc.meas_systems|=1u<<(e.constellation-1);
            struct p1_loc_band_stats *s=&p1_loc.system[e.constellation-1];
            s->entries+=e.observations;s->good+=e.fresh;
            s->code+=e.code;s->edge+=e.edge;s->ms+=e.ms_known;
            if (s->peak10<e.cn10) s->peak10=e.cn10;
            if (e.metrics) {
                if (p1_loc_metric_ok(e.agc100)) {
                    if (!s->agc_n || e.agc100<s->agc_lo) s->agc_lo=e.agc100;
                    if (!s->agc_n || e.agc100>s->agc_hi) s->agc_hi=e.agc100;
                    s->agc_n++;
                }
                if (p1_loc_metric_ok(e.bp100)) {
                    if (!s->bp_n || e.bp100<s->bp_lo) s->bp_lo=e.bp100;
                    if (!s->bp_n || e.bp100>s->bp_hi) s->bp_hi=e.bp100;
                    s->bp_n++;
                }
                s->n++;
            }
        }
        if (e.cn10>p1_loc.meas_best) p1_loc.meas_best=e.cn10;
        if (p1_loc.measurement<=3 || p1_loc.measurement%100==0 || (e.fresh && p1_loc.meas_fresh==e.fresh))
            printf("P1loc: meas=%u entries=%u tracked=%u fresh=%u nonzero=%u peak10=%u clock=%u metrics=%u systems=%u\n",
                p1_loc.measurement,p1_loc.meas_sv,p1_loc.meas_tracked,p1_loc.meas_fresh,p1_loc.meas_signal,
                p1_loc.meas_best,p1_loc.meas_clock,p1_loc.meas_metrics,p1_loc.meas_systems);
        return;
    }
    if (e.message==P1_LOC_ENGINE) {
        if (e.engine!=1) p1_gnss_revoke();
        p1_loc.engine=e.engine;printf("P1loc: engine=%u\n",e.engine);
    } else if (e.message==P1_LOC_SV) {
        p1_loc.lists++;
        p1_loc.last_view=e.visible;p1_loc.last_track=e.tracking;
        p1_loc.last_signal=e.signal;p1_loc.last_search=e.search;
        bool new_peak=e.tracking>p1_loc.tracked || e.signal>p1_loc.signal ||
            e.eph>p1_loc.eph || e.alm>p1_loc.alm;
        if (e.eph>p1_loc.eph) p1_loc.eph=e.eph;
        if (e.alm>p1_loc.alm) p1_loc.alm=e.alm;
        p1_loc.sv_systems|=e.sv_systems;p1_loc.track_systems|=e.track_systems;
        p1_loc.track_lists+=e.tracking!=0;p1_loc.signal_lists+=e.signal!=0;
        if (e.search>p1_loc.searched) p1_loc.searched=e.search;
        p1_loc.extended+=e.expanded;
        p1_loc.flags|=e.sv_flags;
        if (e.cn_valid>p1_loc.cn_valid) p1_loc.cn_valid=e.cn_valid;
        p1_loc.empty+=!e.listed;
        if (e.visible>p1_loc.best) p1_loc.best=e.visible;
        if (e.signal>p1_loc.signal) p1_loc.signal=e.signal;
        if (e.tracking>p1_loc.tracked) p1_loc.tracked=e.tracking;
        if (p1_loc.lists<=3 || p1_loc.lists%10==0 || new_peak)
            printf("P1loc: list=%u visible=%u signal=%u tracking=%u searching=%u extended=%u\n",p1_loc.lists,e.visible,e.signal,e.tracking,e.search,(unsigned)e.expanded);
    } else if (e.message==P1_LOC_NMEA) {
        const struct p1_nmea_epoch *x=&e.epoch;
        p1_loc.long_nmea+=e.nmea_long;
        p1_loc.nmea+=x->good;p1_loc.bad_lines+=x->bad;p1_loc.gsv+=x->gsv;
        p1_loc.gga+=x->gga;p1_loc.qualified+=x->valid;
        if (x->used>p1_loc.gga_used) p1_loc.gga_used=x->used;
        if (x->view>p1_loc.sky) p1_loc.sky=x->view;
        if (x->cn>p1_loc.snr) p1_loc.snr=x->cn;
        if (++p1_loc.epochs<=2 || p1_loc.epochs%20==0)
            printf("P1loc: epoch=%u good=%u bad=%u gsv=%u view=%u cn=%u gga=%u qualified=%u used=%u\n",
                p1_loc.epochs,x->good,x->bad,x->gsv,x->view,x->cn,x->gga,x->valid,x->used);
    } else if (e.message==P1_LOC_POS && p1_loc.active) {
        p1_loc.reports++;
        bool valid=e.valid && p1_loc.started && e.utc>p1_loc.utc && p1_loc.phase==LOC_TRACK;
        if (valid) {p1_loc.utc=e.utc;p1_loc.fixes++;}
        p1_gnss_publish(&e,valid);
        if (p1_loc.reports<=3 || p1_loc.status!=e.status || p1_loc.reports%10==0 || (valid && p1_loc.fixes==1))
            printf("P1loc: report=%u status=%u tech=%u used=%u acc_bits=%u coords=%u timed=%u fixes=%u\n",
                p1_loc.reports,e.status,e.tech,e.used,e.accuracy,(unsigned)e.coords,(unsigned)(e.utc!=0),p1_loc.fixes);
        p1_loc.status=e.status;
        if (P1_LOC_PERIODIC_SESSION && p1_loc.listen && p1_loc.phase==LOC_TRACK && !p1_loc.closing) {
            if (!p1_loc_cycle_report(&p1_loc.cycle,e.status,now_us())) p1_loc.closing=true;
        } else if (e.status>1) p1_loc.closing=true;
    }
}
static void p1_loc_tick(void) {
    if (!p1_loc.checked) {
        p1_loc.policy=hakios_wifi_option("p1_gnss");
        p1_loc.checked=true;
        p1_loc.listen=p1_loc.policy==2 && hakios_wifi_option("p1_meas")==1;
        p1_loc.orbit_enabled=P1_LOC_XTRA_RAM && p1_loc.listen && hakios_wifi_option("p1_xtra")==1;
        p1_loc.query_m1=P1_LOC_START_FIELDS && p1_loc.orbit_enabled && hakios_wifi_option("p1_m1")==1 &&
                hakios_wifi_option("p1_quit")==2 && hakios_wifi_option("p1_slpi")==10 &&
                !hakios_wifi_option("torch") && !hakios_wifi_option("haptic");
        if (!hakios_is_raphael() || (p1_loc.policy!=1 && p1_loc.policy!=2) || hakios_wifi_option("p1_rf") ||
            hakios_wifi_option("p1_rmtfs")!=1 || hakios_wifi_option("ufs_write") ||
            hakios_wifi_option("p1_wan") || hakios_wifi_option("modem") || hakios_wifi_option("p1_bus")) return;
        p1_loc.phase=LOC_WAIT;p1_loc.expiry=now_us()+90000000ull;
    }
    if (p1_loc.phase==LOC_OFF || p1_loc.phase==LOC_DONE) return;
    uint64_t now=now_us();
    if (p1_rf_peer_failed || raphael_wlan_crashed) {p1_loc.errors++;p1_loc_finish();return;}
    if (!p1_loc.port && glink.open && qrtr_peer_known && raphael_sim_started && !p1_rf.test) {
        p1_loc.port=qrtr_open(p1_loc_recv,p1_loc_server,NULL);
        if (!p1_loc.port || qrtr_lookup(p1_loc.port,P1_LOC_SERVICE,2,0)) {p1_loc.errors++;p1_loc_finish();return;}
        printf("P1loc: selected=%u low_power_only=1 nv_ram=1\n",p1_loc.policy);
    }
    if (p1_loc.phase==LOC_WAIT) {
        if (p1_loc.closing || now>=p1_loc.expiry) {p1_loc_finish();return;}
        if (!p1_loc.remote || raphael_modem_mode!=1 || !p1_rf_cache.mode_at ||
            now-p1_rf_cache.mode_at>6500000ull) return;
        p1_loc.phase=LOC_REGISTER;
    }
    if (p1_loc.pending) {
        if (now<p1_loc.deadline) return;
        printf("P1loc: timeout=%u\n",(unsigned)p1_loc.pending);
        p1_loc.pending=0;p1_loc.errors++;p1_loc.closing=true;
        if (p1_loc.phase==LOC_HALT) {p1_loc.active=0;p1_loc_end();}
        else if (p1_loc.phase==LOC_UNSUBSCRIBE) {p1_loc.subscribed=false;p1_loc.phase=LOC_CLEAR;}
        else if (p1_loc.phase==LOC_CLEAR) {p1_loc_finish();return;}
        else p1_loc_end();
    }
    if (p1_loc.phase<LOC_HALT && (p1_loc.closing || raphael_modem_mode!=1 ||
        !p1_rf_cache.mode_at || now-p1_rf_cache.mode_at>6500000ull)) p1_loc_end();
    if (p1_loc.phase==LOC_TRACK && !p1_loc.closing && p1_loc_cycle_idle(&p1_loc.cycle,now)) {
        printf("P1loc: stalled=%u resume=%u\n",p1_loc.reports,(unsigned)p1_loc.cycle.restart);
        p1_loc_end();
    }
    uint16_t msg;
    switch (p1_loc.phase) {
        case LOC_REGISTER: case LOC_CLEAR: msg=P1_LOC_REG;break;
        case LOC_CHECK: msg=P1_LOC_GET_LOCK;break;
        case LOC_AUTO: msg=P1_LOC_MODE;break;
        case LOC_CONFIRM: msg=P1_LOC_GET_MODE;break;
        case LOC_ORIGIN: msg=P1_LOC_ORIGIN;break;
        case LOC_VALIDITY: case LOC_RECHECK: msg=P1_LOC_VALIDITY;break;
        case LOC_TRANSFER: msg=P1_LOC_XTRA;break;
        case LOC_SYSTEMS: msg=P1_LOC_SYSTEMS;break;
        case LOC_RTC: msg=P1_LOC_TIME;break;
        case LOC_SUBSCRIBE: case LOC_UNSUBSCRIBE: msg=P1_LOC_REPORTS;break;
        case LOC_FIELDS: msg=P1_LOC_FIELDS;break;
        case LOC_MESSAGES: msg=P1_LOC_MSGS;break;
        case LOC_TRACK:
            /* Only after an actual navigation epoch, and once per boot.
             * Neither query changes the fix request or the power mode. */
            if (!p1_loc.reports || p1_loc.engine!=1 || p1_loc.closing) return;
            if (p1_loc.query_criteria){p1_loc.query_criteria=false;msg=P1_LOC_CRITERIA;}
            else if (p1_loc.query_power){p1_loc.query_power=false;msg=P1_LOC_GET_LPM;}
            else return;
            break;
        case LOC_LAUNCH: msg=P1_LOC_START;break;
        case LOC_HALT: msg=P1_LOC_STOP;break;
        default: return;
    }
    uint8_t *frame=p1_loc.frame;
    size_t n;
    if (msg==P1_LOC_FIELDS) {
        n=p1_loc_start_fields(frame,sizeof(p1_loc.frame),++p1_loc.tx);
    } else if (msg==P1_LOC_START && p1_loc.use_m1) {
        n=p1_loc_m1_start(frame,sizeof(p1_loc.frame),++p1_loc.tx);
    } else if (msg==P1_LOC_XTRA) {
        p1_loc.setup_ack=p1_loc.setup_ind=p1_loc.setup_status=p1_loc.orbit_ack=0;
        p1_loc.orbit_mask=0;
        n=p1_loc_transfer(frame,sizeof(p1_loc.frame),++p1_loc.tx,p1_loc.orbit,
            p1_loc.orbit_size,p1_loc.orbit_number);
    } else if (p1_loc_readonly(msg) || msg==P1_LOC_MSGS) {
        p1_loc.setup_ack=p1_loc.setup_ind=p1_loc.setup_status=p1_loc.setup_value=0;
        memset(&p1_loc.capability,0,sizeof(p1_loc.capability));
        n=p1_loc_read_request(frame,sizeof(p1_loc.frame),++p1_loc.tx,msg);
    } else if (msg==P1_LOC_REPORTS) {
        p1_loc.setup_ack=p1_loc.setup_ind=p1_loc.setup_status=p1_loc.setup_value=0;
        n=p1_loc_reports(frame,sizeof(p1_loc.frame),++p1_loc.tx,p1_loc.phase==LOC_SUBSCRIBE);
    } else if (msg==P1_LOC_GET_LOCK || msg==P1_LOC_GET_MODE) {
        p1_loc.setup_ack=p1_loc.setup_ind=p1_loc.setup_status=p1_loc.setup_value=0;
        n=p1_loc_query(frame,sizeof(p1_loc.frame),++p1_loc.tx,msg);
    } else if (msg==P1_LOC_MODE || msg==P1_LOC_TIME) {
        clock_sec_t seconds=0;clock_usec_t us=0;
        clock_get_calendar_microtime(&seconds,&us);
        p1_loc.setup_ack=p1_loc.setup_ind=p1_loc.setup_status=0;
        n=p1_loc_setup(frame,sizeof(p1_loc.frame),++p1_loc.tx,msg,(uint64_t)seconds*1000+us/1000);
    } else {
        n=p1_loc_request(frame,sizeof(p1_loc.frame),++p1_loc.tx,msg,p1_loc.phase==LOC_CLEAR);
        if (n && p1_loc.policy==2 && msg==P1_LOC_REG && p1_loc.phase!=LOC_CLEAR) {
            frame[10]|=4;
            if (p1_loc.listen) frame[13]|=1; /* Register Events mask bit 24, never on clear. */
        }
    }
    if (!n || qrtr_out_packet_mode(QRTR_DATA,p1_loc.port->number,p1_loc.node,p1_loc.remote,frame,(uint32_t)n,true)) {
        p1_loc.errors++;
        if (p1_loc.phase==LOC_UNSUBSCRIBE) {p1_loc.subscribed=false;p1_loc.phase=LOC_CLEAR;}
        else if (p1_loc.phase==LOC_HALT) {p1_loc.active=0;p1_loc_end();}
        else if (p1_loc.registered && p1_loc.phase!=LOC_CLEAR) p1_loc_end();
        else p1_loc_finish();
        return;
    }
    if (msg==P1_LOC_REPORTS && p1_loc.phase==LOC_SUBSCRIBE) p1_loc.subscribed=true;
    if (msg==P1_LOC_START) p1_loc.active=1; /* includes an unacknowledged request */
    p1_loc.pending=msg;p1_loc.deadline=now+(msg==P1_LOC_XTRA?5000000ull:1500000ull);
    printf("P1loc: sent=%u tx=%u bytes=%u mode=%d\n",(unsigned)msg,(unsigned)p1_loc.tx,(unsigned)n,raphael_modem_mode);
}
static void p1_loc_close(void) {
    p1_gnss_revoke();
    if (p1_loc.orbit_enabled) printf("P1recv: published=%u accepted=%u rejected=%u cleared=1\n",
        p1_gnss_seen,p1_gnss_sent,p1_gnss_rejected);
    if (p1_loc.phase==LOC_OFF) return;
    if (p1_loc.port) qrtr_close(p1_loc.port);
    p1_loc.port=NULL;
    if (p1_loc.orbit_enabled) printf("P1loc: xtra_completed=%u bytes_planned=%u\n",
        p1_loc.orbit_completed,p1_loc.orbit_size);
    if (p1_loc.listen) printf("P1loc: subscription=1 released=%u\n",(unsigned)!p1_loc.subscribed);
    if (p1_loc.listen) {
        printf("P1loc: periodic=1 timeouts=%u continued=%u restarts=%u\n",
            p1_loc.cycle.timeouts,p1_loc.cycle.continued,p1_loc.cycle.restarts);
        printf("P1loc: eph=%u alm=%u sv_systems=%u track_systems=%u track_lists=%u signal_lists=%u\n",
            p1_loc.eph,p1_loc.alm,p1_loc.sv_systems,p1_loc.track_systems,p1_loc.track_lists,p1_loc.signal_lists);
        printf("P1loc: channels=%u overflow=%u\n",p1_loc.n_channels,p1_loc.overflow);
        for (unsigned i=0;i<p1_loc.n_channels;i++) {
            const struct p1_loc_rf_channel *x=&p1_loc.channels[i];
            printf("P1loc: band=%u sys=%u tagged=%u lo=%u hi=%u blocks=%u entries=%u fresh=%u code=%u edge=%u ms=%u peak10=%u\n",
                i,x->system,(unsigned)x->tagged,(unsigned)x->mask,(unsigned)(x->mask>>32),x->blocks,x->entries,
                x->fresh,x->code,x->edge,x->ms,x->peak10);
            printf("P1loc: gain=%u valid=%u min=%d max=%d normal=%u high=%u low=%u other=%u\n",
                i,x->bp_count,x->bp_min,x->bp_max,x->state[0],x->state[1],x->state[2],x->state[3]);
        }
        for (unsigned i=0;i<8;i++) {
            if (!(p1_loc.meas_systems&(1u<<i))) continue;
            const struct p1_loc_band_stats *s=&p1_loc.system[i];
            printf("P1loc: rf_system=%u agc_valid=%u bp_valid=%u\n",i+1,s->agc_n,s->bp_n);
            printf("P1loc: system=%u count=%u agc_lo=%d agc_hi=%d bp_lo=%d bp_hi=%d entries=%u fresh=%u code=%u edge=%u ms=%u peak10=%u\n",
                i+1,s->n,s->agc_lo,s->agc_hi,s->bp_lo,s->bp_hi,s->entries,s->good,s->code,s->edge,s->ms,s->peak10);
        }
    }
    if (p1_loc.listen)
        printf("P1loc: measured=%u entries=%u tracked=%u fresh=%u nonzero=%u peak10=%u clock=%u metrics=%u systems=%u barred=%u\n",
            p1_loc.measurement,p1_loc.meas_sv,p1_loc.meas_tracked,p1_loc.meas_fresh,p1_loc.meas_signal,
            p1_loc.meas_best,p1_loc.meas_clock,p1_loc.meas_metrics,p1_loc.meas_systems,p1_loc.meas_excluded);
    printf("P1loc: searched=%u extended_sv=%u expanded_nmea=%u high_accuracy=1\n",p1_loc.searched,p1_loc.extended,p1_loc.long_nmea);
    printf("P1loc: epochs=%u bad=%u gga=%u qualified=%u used=%u cn=%u cn_fields=%u sv_flags=%u\n",
        p1_loc.epochs,p1_loc.bad_lines,p1_loc.gga,p1_loc.qualified,p1_loc.gga_used,p1_loc.snr,p1_loc.cn_valid,p1_loc.flags);
    printf("P1loc: standalone=%u rtc=%u omitted=%u nmea=%u gsv=%u view=%u\n",
        p1_loc.mode_ok,p1_loc.time_ok,p1_loc.empty,p1_loc.nmea,p1_loc.gsv,p1_loc.sky);
    printf("P1loc: done=%u registered=%u started=%u stopped=%u cleared=%u reports=%u lists=%u best=%u signal=%u tracked=%u fixes=%u errors=%u ignored=%u\n",
        (unsigned)(p1_loc.phase==LOC_DONE),p1_loc.registered,p1_loc.started,p1_loc.stopped,p1_loc.cleared,
        p1_loc.reports,p1_loc.lists,p1_loc.best,p1_loc.signal,p1_loc.tracked,p1_loc.fixes,p1_loc.errors,p1_loc.ignored);
}
