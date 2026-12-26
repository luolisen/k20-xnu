/* Query Apple's actual video controls without an output, photo or preview. */
#import <AVFoundation/AVFoundation.h>
#import <Foundation/Foundation.h>
#include <math.h>
#include <stdio.h>
#include <unistd.h>
int main(void) {
    @autoreleasepool {
        setvbuf(stdout,NULL,_IONBF,0);
        AVCaptureDevice *d=[AVCaptureDevice defaultDeviceWithMediaType:AVMediaTypeVideo];
        if(!d || d.position!=AVCaptureDevicePositionBack){printf("K20/P1 AV no rear\n");return 1;}
        NSError *err=nil;
        CGFloat lo=d.minAvailableVideoZoomFactor,hi=d.maxAvailableVideoZoomFactor;
        printf("K20/P1 AV af=%d caf=%d point=%d min=%.3f max=%.3f format=%.3f\n",
               [d isFocusModeSupported:AVCaptureFocusModeAutoFocus],
               [d isFocusModeSupported:AVCaptureFocusModeContinuousAutoFocus],
               d.isFocusPointOfInterestSupported,(double)lo,(double)hi,(double)d.activeFormat.videoMaxZoomFactor);
        if(!isfinite(lo)||!isfinite(hi)||lo>1||hi<2)return 2;
        if(![d lockForConfiguration:&err]){
            printf("K20/P1 AV lock error=%ld\n",(long)err.code);return 3;
        }
        int rc=0;
        CGFloat initial=d.videoZoomFactor;
        const CGFloat goals[]={1.25,2,1};
        @try {
            for(size_t i=0;i<sizeof(goals)/sizeof(*goals);i++){
                d.videoZoomFactor=goals[i];
                [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.35]];
                CGFloat v=d.videoZoomFactor;
                printf("K20/P1 AV zoom target=%.3f actual=%.3f\n",(double)goals[i],(double)v);
                if(!isfinite(v) || fabs(v-goals[i])>.01)rc=4;
            }
        } @catch (NSException *ex) {
            (void)ex;printf("K20/P1 AV zoom exception\n");rc=5;
        } @finally {
            @try { d.videoZoomFactor=initial; }
            @catch (NSException *ex) {(void)ex;rc=6;}
            [d unlockForConfiguration];
        }
        printf("K20/P1 AV zoom rc=%d restored=%d\n",rc,fabs(d.videoZoomFactor-initial)<.01);
        return rc;
    }
}
