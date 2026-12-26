/* One result per RAM boot. No NCI message or tag identifiers cross this ABI. */
#ifndef P1_NCI_STATE_H
#define P1_NCI_STATE_H
#define P1_NCI_STATE_VERSION 1u
struct p1_nci_state {
    uint32_t abi, core, version, maker, interfaces, max_control;
    uint32_t map, poll, stop, ms, tx, rx;
    uint32_t discovery, activation, deactivation, other, interleaved;
    uint32_t idle, restored, safe, reset, io;
};
_Static_assert(sizeof(struct p1_nci_state)==88,"NCI readout layout");
#endif
