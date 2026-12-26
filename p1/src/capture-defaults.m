/* Supply the tested AVC format on a fresh Camera domain. Leave all
 * explicit choices intact. No camera activation or UI automation here. */
#import <Foundation/Foundation.h>
#include "store-av-profile.h"
__attribute__((constructor)) static void setCaptureDefault(void) {
    @autoreleasepool {
        if(!p1_store_av_running())return;
        NSString *domain=NSBundle.mainBundle.bundleIdentifier;
        if(![domain isEqualToString:@"com.apple.camera"])return;
        NSUserDefaults *defaults=NSUserDefaults.standardUserDefaults;
        NSString *key=@"CAMUserPreferenceCaptureEncodingBehavior";
        if(![defaults persistentDomainForName:domain][key])
            [defaults setInteger:1 forKey:key];
    }
}
