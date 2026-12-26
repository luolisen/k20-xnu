/* The command-line helper has no UIApplication scene. Run the main run loop
 * for StoreKit completions and observe the two public storefront APIs
 * independently. Only validity bits and elapsed time leave this process. */
extern void p1_current_storefront(void (*callback)(int32_t,int32_t,int32_t));
static unsigned p1_store_done,p1_main_turns;
static double p1_store_start;
static void p1_store_result(int api,int present,int region,int identifier,int error) {
    dispatch_async(dispatch_get_main_queue(),^{
        p1_store_done|=1u<<api;
        fprintf(stderr,"P1store: api=%d present=%d region=%d identifier=%d exception=%d ms=%llu\n",
            api,present,region,identifier,error,
            (unsigned long long)((NSProcessInfo.processInfo.systemUptime-p1_store_start)*1000));
    });
}
static void p1_store_swift(int32_t p,int32_t r,int32_t i) {
    p1_store_result(1,p,r,i,0);
}
static int p1_catalog_async(void) {
    if (![NSThread isMainThread] || !allowed() || !routed()) return 3;
    p1_store_start=NSProcessInfo.processInfo.systemUptime;
    NSBundle *bundle=NSBundle.mainBundle;
    fprintf(stderr,"P1store: begin=1 bundle=%d app=%d main=1\n",
            bundle.bundleIdentifier.length>0,[bundle.bundlePath.pathExtension isEqualToString:@"app"]);
    dispatch_async(dispatch_get_main_queue(),^{p1_main_turns++;});
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0),^{
        @autoreleasepool {
            @try {
                SKStorefront *value=[SKPaymentQueue defaultQueue].storefront;
                p1_store_result(0,value!=nil,value.countryCode.length==3,value.identifier.length>0,0);
            } @catch (NSException *e) { (void)e;p1_store_result(0,0,0,0,1); }
        }
    });
    p1_current_storefront(p1_store_swift);
    int result=p1_catalog_product();
    dispatch_async(dispatch_get_main_queue(),^{p1_main_turns++;});
    while((p1_store_done!=3 || p1_main_turns<2) && allowed() &&
          NSProcessInfo.processInfo.systemUptime-p1_store_start<60.0)
        @autoreleasepool {
            if(![[NSRunLoop mainRunLoop] runMode:NSDefaultRunLoopMode
                  beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.2]]) usleep(20000);
        }
    fprintf(stderr,"P1store: finished=%u turns=%u guard=%d route=%d ms=%llu\n",
            p1_store_done,p1_main_turns,allowed(),routed(),
            (unsigned long long)((NSProcessInfo.processInfo.systemUptime-p1_store_start)*1000));
    return result;
}
