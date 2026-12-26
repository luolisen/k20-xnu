/* Disposable service only. Request two transients through iOS itself.
 * Do not open the ERM device, synthesize PCM or change any preference. */
#import <CoreHaptics/CoreHaptics.h>
static void run_haptics(void) {
    @try {
        NSError *error=nil;
        BOOL capable=[CHHapticEngine capabilitiesForHardware].supportsHaptics;
        CHHapticEngine *engine=capable?[[CHHapticEngine alloc] initAndReturnError:&error]:nil;
        engine.playsHapticsOnly=YES;
        BOOL running=engine && [engine startAndReturnError:&error];
        printf("P1core: capable=%d created=%d running=%d error=%ld\n",
               capable,engine!=nil,running,(long)error.code);
        if(!running)return;
        NSArray *params=@[
            [[CHHapticEventParameter alloc] initWithParameterID:CHHapticEventParameterIDHapticIntensity value:1.0f],
            [[CHHapticEventParameter alloc] initWithParameterID:CHHapticEventParameterIDHapticSharpness value:0.5f]];
        NSMutableArray *events=[NSMutableArray array];
        for (unsigned i=0;i<2;i++) {
            [events addObject:[[CHHapticEvent alloc] initWithEventType:CHHapticEventTypeHapticTransient
                    parameters:params relativeTime:0.20+1.5*i]];
        }
        CHHapticPattern *pattern=[[CHHapticPattern alloc] initWithEvents:events parameters:@[] error:&error];
        id<CHHapticPatternPlayer> player=pattern?[engine createPlayerWithPattern:pattern error:&error]:nil;
        BOOL started=player && [player startAtTime:CHHapticTimeImmediate error:&error];
        printf("P1core: pattern=%d player=%d started=%d error=%ld\n",
               pattern!=nil,player!=nil,started,(long)error.code);
        for (unsigned i=0;i<60 && started;i++)
            [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.05]];
        [engine stopWithCompletionHandler:nil];
        printf("P1core: stop=1 events=%lu\n",(unsigned long)events.count);
    } @catch(NSException *e) {
        (void)e;puts("P1core: exception=1");
    }
}
