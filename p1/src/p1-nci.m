/* RAM-only status consumer. Neither a reader session nor a tag command. */
#import <Foundation/Foundation.h>
#import <CoreNFC/NFCReaderSession.h>
#import <CoreNFC/NFCNDEFReaderSession.h>
#include <sys/sysctl.h>
#include <unistd.h>
#include "p1-nci-state.h"

int main(void) {
    @autoreleasepool {
        struct p1_nci_state s={0},again={0};
        size_t size=sizeof(s);
        if (sysctlbyname("kern.p1_nci_state",&s,&size,NULL,0) ||
            size!=sizeof(s) || s.abi!=P1_NCI_STATE_VERSION) {
            fprintf(stderr,"P1nuser: missing=1\n");return 2;
        }
        fprintf(stderr,"P1nuser: abi=%u core=%u version=%u maker=%u interfaces=%u max=%u map=%u poll=%u stop=%u ms=%u tx=%u rx=%u discovery=%u activation=%u deactivation=%u other=%u interleaved=%u idle=%u restored=%u safe=%u reset=%u io=%u\n",
            s.abi,s.core,s.version,s.maker,s.interfaces,s.max_control,s.map,s.poll,s.stop,s.ms,
            s.tx,s.rx,s.discovery,s.activation,s.deactivation,s.other,s.interleaved,s.idle,s.restored,s.safe,s.reset,s.io);
        if (!s.core || !s.idle || !s.restored || !s.safe || s.io || s.reset) return 3;
        /* Give launchd time to finish the normal desktop startup. Observe
         * public API values in this helper's own process and entitlement context. */
        sleep(45);
        int base=-1,ndef=-1;
        @try { base=!![NFCReaderSession readingAvailable]; }
        @catch (NSException *e) { (void)e; }
        @try { ndef=!![NFCNDEFReaderSession readingAvailable]; }
        @catch (NSException *e) { (void)e; }
        size=sizeof(again);
        int stable=!sysctlbyname("kern.p1_nci_state",&again,&size,NULL,0) &&
            size==sizeof(again) && !memcmp(&s,&again,size);
        fprintf(stderr,"P1cnfc: base=%d ndef=%d stable=%d session=0\n",base,ndef,stable);
        return stable && base>=0 && ndef>=0 ? 0 : 4;
    }
}
