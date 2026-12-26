/* Temporary interactive audio image only. Public HTTPS HEADs to the three
 * sites under test. No body, credentials, cookies, redirects or address logs.
 * Keep default TLS verification and honour a lost Wi-Fi route. */
#import <Foundation/Foundation.h>
#import <CoreFoundation/CoreFoundation.h>
#import <arpa/inet.h>
#import <ifaddrs.h>
#import <net/if.h>
#import <sys/socket.h>
#import <unistd.h>
typedef const struct __SCDynamicStore *SCDynamicStoreRef;
extern SCDynamicStoreRef SCDynamicStoreCreate(CFAllocatorRef,CFStringRef,void *,void *);
extern CFPropertyListRef SCDynamicStoreCopyValue(SCDynamicStoreRef,CFStringRef);
static BOOL routed(void) {
    SCDynamicStoreRef sc=SCDynamicStoreCreate(NULL,CFSTR("P1Reachability"),NULL,NULL);
    if(!sc)return NO;
    CFPropertyListRef root=SCDynamicStoreCopyValue(sc,CFSTR("State:/Network/Global/IPv4"));
    CFRelease(sc);
    if (!root)return NO;
    CFTypeRef device=NULL;
    if(CFGetTypeID(root)==CFDictionaryGetTypeID())
        device=CFDictionaryGetValue((CFDictionaryRef)root,CFSTR("PrimaryInterface"));
    BOOL ok=device&&CFEqual(device,CFSTR("en0"));
    CFRelease(root);
    return ok;
}
@interface P1PathCheck : NSObject <NSURLSessionTaskDelegate>
@property (atomic, strong) NSURLSessionTaskTransactionMetrics *metric;
@property (atomic) NSInteger result;
@property (atomic) NSInteger code;
@property (nonatomic, strong) dispatch_semaphore_t ready;
@end
@implementation P1PathCheck
- (void)URLSession:(NSURLSession *)s task:(NSURLSessionTask *)t willPerformHTTPRedirection:(NSHTTPURLResponse *)r
        newRequest:(NSURLRequest *)req completionHandler:(void (^)(NSURLRequest *))next {
    (void)s;(void)t;(void)r;(void)req;next(nil);
}
- (void)URLSession:(NSURLSession *)s task:(NSURLSessionTask *)t didFinishCollectingMetrics:(NSURLSessionTaskMetrics *)m {
    (void)s;(void)t;self.metric=m.transactionMetrics.lastObject;
}
- (void)URLSession:(NSURLSession *)s task:(NSURLSessionTask *)t didCompleteWithError:(NSError *)e {
    (void)s;self.code=e?([e.domain isEqualToString:NSURLErrorDomain]?e.code:1):0;
    self.result=[t.response isKindOfClass:NSHTTPURLResponse.class]?((NSHTTPURLResponse *)t.response).statusCode:0;
    dispatch_semaphore_signal(self.ready);
}
@end
static void sample(unsigned n,unsigned target,NSString *url) {
    P1PathCheck *check=[P1PathCheck new];
    check.ready=dispatch_semaphore_create(0);
    NSURLSessionConfiguration *c=[NSURLSessionConfiguration ephemeralSessionConfiguration];
    c.HTTPCookieStorage=nil;c.HTTPShouldSetCookies=NO;c.URLCredentialStorage=nil;c.URLCache=nil;
    c.allowsCellularAccess=NO;c.waitsForConnectivity=NO;
    c.requestCachePolicy=NSURLRequestReloadIgnoringLocalCacheData;
    c.timeoutIntervalForRequest=7;c.timeoutIntervalForResource=9;
    NSURLSession *s=[NSURLSession sessionWithConfiguration:c delegate:check delegateQueue:nil];
    NSMutableURLRequest *r=[NSMutableURLRequest requestWithURL:[NSURL URLWithString:url]];
    r.HTTPMethod=@"HEAD";r.HTTPShouldHandleCookies=NO;
    NSTimeInterval start=NSProcessInfo.processInfo.systemUptime;
    [[s dataTaskWithRequest:r] resume];
    long timeout=dispatch_semaphore_wait(check.ready,dispatch_time(DISPATCH_TIME_NOW,12*NSEC_PER_SEC));
    [s invalidateAndCancel];
    NSURLSessionTaskTransactionMetrics *m=check.metric;
    struct in_addr a;struct in6_addr b;
    const char *peer=m.remoteAddress.UTF8String;
    int family=!peer?0:inet_pton(AF_INET,peer,&a)==1?4:inet_pton(AF_INET6,peer,&b)==1?6:0;
    fprintf(stderr,"P1path: n=%u site=%u done=%d err=%ld http=%ld metric=%d dns=%d/%d connect=%d/%d tls=%d/%d response=%d family=%d ms=%llu\n",
      n,target,!timeout,(long)check.code,(long)check.result,m!=nil,!!m.domainLookupStartDate,!!m.domainLookupEndDate,
      !!m.connectStartDate,!!m.connectEndDate,!!m.secureConnectionStartDate,!!m.secureConnectionEndDate,
      !!m.responseStartDate,family,(unsigned long long)((NSProcessInfo.processInfo.systemUptime-start)*1000));
}
int main(void) {
    @autoreleasepool {
        NSArray *targets=@[@"https://www.bing.com/",@"https://apps.apple.com/",@"https://www.bilibili.com/"];
        unsigned n=0;
        fprintf(stderr,"P1path: waiting en0 cap=24\n");
        for(unsigned i=0;i<720 && n<24;i++)@autoreleasepool {
            sleep(3);
            if(!routed())continue;
            unsigned site=n%3;
            sample(n++,site,targets[site]);
            sleep(17);
        }
        fprintf(stderr,"P1path: done n=%u\n",n);
    }
}
