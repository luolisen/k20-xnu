/* Anonymous RAM workload. Fresh public responses must precede the URL and
 * native StoreKit checks independently. No cache, account, receipt, payment,
 * parameter derived from an account, or synthetic storefront. */
static BOOL p1_catalog_ready(unsigned phase) {
    for(unsigned retry=0;retry<3;retry++) @autoreleasepool {
        if(!allowed() || !routed())break;
        unsigned round=phase*3+retry;
        BOOL bag=sample(round,0,@"https://bag.itunes.apple.com/bag.xml",YES);
        BOOL ok=bag && allowed() && routed() &&
                sample(round,1,@"https://itunes.apple.com/lookup?id=361309726",YES) &&
                allowed() && routed();
        if(ok) {
            fprintf(stderr,"P1gate: phase=%u ready=1 attempt=%u\n",phase,retry+1);
            return YES;
        }
        if(retry<2)sleep(5);
    }
    fprintf(stderr,"P1gate: phase=%u ready=0 attempt=0\n",phase);
    return NO;
}

static unsigned p1_error_kind(NSError *e) {
    if(!e)return 0;
    NSArray *domains=@[SKErrorDomain,NSURLErrorDomain,NSCocoaErrorDomain,NSPOSIXErrorDomain,
        @"AMSErrorDomain",@"ASDErrorDomain",@"NSOSStatusErrorDomain",@"SSErrorDomain"];
    NSUInteger index=[domains indexOfObject:e.domain];
    return index==NSNotFound?255:(unsigned)index+1;
}

static int p1_catalog_product(void) {
    if(![NSThread isMainThread] || !routed() || !allowed())return 3;
    double start=NSProcessInfo.processInfo.systemUptime;
    fprintf(stderr,"P1product: begin=1 main=1 present=0\n");
    __block BOOL done=NO,loaded=NO,main=NO;
    __block NSError *problem=nil;
    BOOL exception=NO;
    @try {
        __attribute__((objc_precise_lifetime)) SKStoreProductViewController *vc=
            [[SKStoreProductViewController alloc] init];
        [vc loadProductWithParameters:@{SKStoreProductParameterITunesItemIdentifier:@361309726}
             completionBlock:^(BOOL ok,NSError *e) {
                 // StoreKit specifies a main-thread completion.
                 if (![NSThread isMainThread])return;
                 main=YES;loaded=ok;problem=e;done=YES;
             }];
        while(!done && allowed() && NSProcessInfo.processInfo.systemUptime-start<45.0)
            @autoreleasepool {
                if(![[NSRunLoop mainRunLoop] runMode:NSDefaultRunLoopMode
                       beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.2]])usleep(20000);
            }
    } @catch(NSException *e) { (void)e;exception=YES; }
    id cause=problem.userInfo[NSUnderlyingErrorKey];
    NSError *under=[cause isKindOfClass:NSError.class]?cause:nil;
    fprintf(stderr,"P1product: done=%d loaded=%d main=%d exception=%d guard=%d route=%d domain=%u code=%ld underlying=%u cause=%ld ms=%llu\n",
        done,loaded,main,exception,allowed(),routed(),p1_error_kind(problem),(long)problem.code,
        p1_error_kind(under),(long)under.code,
        (unsigned long long)((NSProcessInfo.processInfo.systemUptime-start)*1000));
    return done && loaded && !problem && !exception?0:5;
}
