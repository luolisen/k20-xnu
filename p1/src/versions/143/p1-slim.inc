/* One bounded ADSP QRTR client on Raphael. Only the ADSP link thread
 * delivers packets here. The Wi-Fi and modem QMI transports stay untouched.
 * Protocol: pinned MiCode drivers/slimbus/slim-msm{,-ngd}.c, SLIMbus v1.
 * 1 SELECT, 2 balanced power request, 3 read-only NGD status while active.
 * 4 bounded register capability exchange, 5 address queries and read-only ID.
 * 6 adds an independent power survey before 5. 7 isolated codec wake and rollback.
 * 8 adds a RAM-only capture clock probe with no DMA or recording.
 * 9 adds one finite PCM test. 10 runs only while the iOS audio input is open. */
#define HAKIOS_QMI_NO_KERNEL_CONNECT
#include <sys/hakios.qmi.h>
#undef HAKIOS_QMI_NO_KERNEL_CONNECT
#define P1_SLIM_SERVICE 0x301u
#define P1_SLIM_SELECT  0x0020u
#define P1_SLIM_POWER   0x0021u
#define P1_SLIM_CLIENT  0x4000u  /* first ephemeral port on this dedicated QRTR link */

static LCK_MTX_DECLARE(p1_slim_lock, &adsp_lock_group);
static uint32_t p1_slim_mode;
static bool p1_input_path_safe;
static bool p1_input_mode(void) {return p1_slim_mode==9 || p1_slim_mode==10;}
static struct {
    uint32_t peer, server;
    uint16_t transaction, request, result, error;
    bool lost, waiting, answered;
} p1_slim;

static void
p1_slim_event(const struct qrtr_header *h, const struct qrtr_control *c)
{
    if (!p1_slim_mode || !h->from_node || h->from_node == QRTR_US || h->from_node >= QRTR_CONTROL) return;
    lck_mtx_lock(&p1_slim_lock);
    if (c->command == QRTR_HELLO && h->size >= 4) {
        if (p1_slim.peer) p1_slim.lost = true;
        else p1_slim.peer = h->from_node;
    } else if (p1_slim.peer == h->from_node) {
        if (c->command == QRTR_BYE) p1_slim.lost = true;
        if ((c->command == QRTR_NEW_SERVER || c->command == QRTR_DEL_SERVER) &&
            h->size >= sizeof(*c) && c->words[2] == p1_slim.peer) {
            bool match = c->words[0] == P1_SLIM_SERVICE && c->words[1] == 1;
            uint32_t port = c->words[3];
            if (c->command == QRTR_DEL_SERVER || !match) {
                if (port && port == p1_slim.server) p1_slim.lost = true;
            } else if (!port || port >= QRTR_CONTROL || (p1_slim.server && port != p1_slim.server)) {
                p1_slim.lost = true;
            } else p1_slim.server = port;
        }
    }
    lck_mtx_unlock(&p1_slim_lock);
}

static bool
p1_slim_receive(const struct qrtr_header *h, const uint8_t *b)
{
    if (!p1_slim_mode || h->type != QRTR_DATA || h->to_node != QRTR_US || h->to_port != P1_SLIM_CLIENT) return false;
    lck_mtx_lock(&p1_slim_lock);
    /* This service's response contains one mandatory 4-byte result TLV.
     * An empty, extended, foreign, stale or duplicate reply never grants a vote. */
    if (p1_slim.waiting && !p1_slim.answered && !p1_slim.lost && h->from_node == p1_slim.peer &&
        h->from_port == p1_slim.server && h->size == 14 && b[0] == QMI_RESPONSE &&
        (b[1] | b[2] << 8) == p1_slim.transaction && (b[3] | b[4] << 8) == p1_slim.request &&
        b[5] == 7 && !b[6] && b[7] == 2 && b[8] == 4 && !b[9]) {
        p1_slim.result = b[10] | b[11] << 8;
        p1_slim.error = b[12] | b[13] << 8;
        p1_slim.answered = true;
    }
    lck_mtx_unlock(&p1_slim_lock);
    return true;
}

struct p1_slim_select {
    uint32_t instance, mode;
};
static const struct qmi_elem_info p1_slim_selector[] = {
    { QMI_UNSIGNED_4_BYTE, 1, 4, NO_ARRAY, 1, offsetof(struct p1_slim_select, instance), NULL },
    { QMI_UNSIGNED_4_BYTE, 1, 4, NO_ARRAY, 0x10, offsetof(struct p1_slim_select, mode), NULL },
    { .data_type = QMI_EOTI },
};

/* Owner: whole_thread with dsp_lock held. IRQ/data delivery takes only
 * p1_slim_lock. No GLINK send, wait or logging under that lock. */
static bool
p1_slim_call(uint32_t peer, uint32_t port, uint16_t message,
    const struct qmi_elem_info *ei, const void *request, unsigned expected)
{
    uint8_t buffer[21];
    uint16_t transaction;
    lck_mtx_lock(&p1_slim_lock);
    if (p1_slim.lost || !peer || !port || p1_slim.peer != peer || p1_slim.server != port ||
        p1_slim.waiting || p1_slim.transaction == 0xffff) {
        lck_mtx_unlock(&p1_slim_lock);
        return false;
    }
    transaction = ++p1_slim.transaction;
    p1_slim.request = message;
    p1_slim.result = p1_slim.error = 0xffff;
    p1_slim.answered = false;
    p1_slim.waiting = true;
    lck_mtx_unlock(&p1_slim_lock);
    int n = hakios_qmi_encode(QMI_REQUEST, message, transaction, ei, request, buffer, sizeof(buffer));
    uint64_t began = now_us();
    int sent = n > 0 && (unsigned)n == expected && expected <= sizeof(buffer) ?
        qrtr_out_packet(QRTR_DATA, P1_SLIM_CLIENT, peer, port, buffer, (uint32_t)n) : EINVAL;
    uint64_t start = now_us();
    for (;;) {
        lck_mtx_lock(&p1_slim_lock);
        if (sent || p1_slim.lost || p1_slim.answered || now_us() - start >= 1000000) break;
        lck_mtx_unlock(&p1_slim_lock);
        sleep_ms(1);
    }
    bool answered = p1_slim.answered, lost = p1_slim.lost;
    unsigned result = p1_slim.result, error = p1_slim.error;
    p1_slim.waiting = false;
    lck_mtx_unlock(&p1_slim_lock);
    tell("P1slim: msg=%u txn=%u sent=%d answered=%u result=%u error=%u lost=%u us=%llu\n",
        (unsigned)message, (unsigned)transaction, sent, (unsigned)answered, result, error,
        (unsigned)lost, (unsigned long long)(now_us() - began));
    return !sent && answered && !lost && !result && !error;
}

static const struct qmi_elem_info p1_slim_pm[] = {
    { QMI_UNSIGNED_4_BYTE, 1, 4, NO_ARRAY, 1, 0, NULL },
    { .data_type = QMI_EOTI },
};

static bool
p1_slim_status(uint32_t peer, uint32_t port)
{
    /* First 16 KiB of slimbus_physical, cell-index 1. The pinned NGD
     * driver reads these only after the synchronous ACTIVE acknowledgement. */
    vm_offset_t base = ml_io_map_unmappable(0x171c0000u, 0x4000u, VM_WIMG_IO);
    if (!base) return false;
    lck_mtx_lock(&p1_slim_lock);
    bool usable = p1_slim.peer == peer && p1_slim.server == port && !p1_slim.lost &&
        p1_slim.answered && p1_slim.request == P1_SLIM_POWER && !p1_slim.result && !p1_slim.error;
    uint32_t ver = 0, status = 0, cfg = 0;
    if (usable) {
        ver = rd(base) >> 16;
        usable = ver != 0xffff;
        if (usable) {
            vm_offset_t ngd = base + (ver ? 0x1000u : 0x800u);
            status = rd(ngd + 4);
            cfg = rd(ngd);
            usable = status != 0xffffffffu && cfg != 0xffffffffu;
        }
    }
    lck_mtx_unlock(&p1_slim_lock);
    ml_io_unmap(base, 0x4000u);
    tell("P1ngd: valid=%u version=%u status=%u cfg=%u laddr=%u writes=0\n",
        (unsigned)usable, ver, status, cfg, (status >> 1) & 1u);
    return usable;
}

#include "p1-ngd.inc"

static void
p1_slim_probe(void)
{
    if (!p1_slim_mode || p1_slim_mode > 10 || !hakios_is_raphael()) return;
    lck_mtx_lock(&dsp_lock);
    lck_mtx_lock(&p1_slim_lock);
    uint32_t peer = p1_slim.peer, port = p1_slim.server;
    bool ready = dsp_started && peer && port && !p1_slim.lost &&
        (!p1_slim.transaction || (p1_slim_mode==10 && p1_slim.transaction%3==0 && p1_slim.transaction<=65532));
    lck_mtx_unlock(&p1_slim_lock);
    if (p1_slim_mode==10 && !ready) p1_input_path_safe=false;
    tell("P1slim: begin mode=%u service=%u ready=%u\n", p1_slim_mode, P1_SLIM_SERVICE, (unsigned)ready);
    if (ready) {
        /* cell-index 1 from the verified Raphael DT; ADSP is master. */
        struct p1_slim_select req = { .instance = 1u >> 1, .mode = 2 };
        unsigned codec_reads = 0;
        if (p1_slim_mode==10) lck_mtx_unlock(&dsp_lock);
        bool ok = p1_slim_call(peer, port, P1_SLIM_SELECT, p1_slim_selector, &req, 21);
        if (ok && p1_slim_mode >= 2) {
            uint32_t on = 2, off = 1;
            bool active = p1_slim_call(peer, port, P1_SLIM_POWER, p1_slim_pm, &on, 14);
            bool inspected = active && (p1_slim_mode >= 4 ? p1_ngd_capability(peer, port, &codec_reads) :
                p1_slim_mode == 3 && p1_slim_status(peer, port));
            /* The vote may have arrived even when its reply was lost. As
             * in ngd_slim_power_up(), try INACTIVE on the same live service. */
            bool released = p1_slim_call(peer, port, P1_SLIM_POWER, p1_slim_pm, &off, 14);
            if (p1_slim_mode==10 && (!active || !released)) p1_input_path_safe=false;
            tell("P1slim: active=%u inspected=%u released=%u\n",
                (unsigned)active, (unsigned)inspected, (unsigned)released);
        }
        struct qrtr_control gone = { .command = QRTR_DEL_CLIENT, .words = { QRTR_US, P1_SLIM_CLIENT } };
        int close = qrtr_out_packet(QRTR_DEL_CLIENT, P1_SLIM_CLIENT, peer, QRTR_CONTROL, &gone, sizeof(gone));
        if (p1_slim_mode==10) {
            lck_mtx_lock(&dsp_lock);
            if (!ok || close) p1_input_path_safe=false;
        }
        tell("P1slim: end selected=%u close=%d codec_access=%u\n", (unsigned)ok, close, (unsigned)(codec_reads != 0));
    }
    lck_mtx_unlock(&dsp_lock);
}
