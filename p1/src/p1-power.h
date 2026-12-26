/* Private XNU -> xnuloader return ABI. x2=0 and x3=action at the return
 * stub. For an exception x3 is ESR and must never be treated as an action. */
#ifndef P1_POWER_H
#define P1_POWER_H
#define P1_STOP_USB    0x503153544f505553ULL
#define P1_RESET_COLD  0x50315245424f4f54ULL
#define P1_RESET_OFF   0x5031504f574f4646ULL
/* UEFI spec EFI_RESET_TYPE, Mu_Basecore/MdePkg/Include/Uefi/UefiMultiPhase.h */
static inline int
p1_reset_type(unsigned long long reason, unsigned long long code,
    int clean, int usb_stop, int installed)
{
    if (reason || !clean || usb_stop || !installed) return -1;
    if (code == P1_RESET_COLD) return 0;
    if (code == P1_RESET_OFF) return 2;
    return -1;
}
#endif
