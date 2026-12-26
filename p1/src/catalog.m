/* Temporary system only. Anonymous public HTTPS, no account access,
 * redirects, stored responses, credentials, purchases or sign-in attempts. */
#import <Foundation/Foundation.h>
#import <CoreFoundation/CoreFoundation.h>
#import <StoreKit/SKPaymentQueue.h>
#import <StoreKit/SKStorefront.h>
#ifdef P1_CATALOG_PRODUCT
#import <StoreKit/SKStoreProductViewController.h>
#import <StoreKit/SKError.h>
#endif
#import <sys/sysctl.h>
#import <unistd.h>
typedef const struct __SCDynamicStore *SCDynamicStoreRef;
extern SCDynamicStoreRef SCDynamicStoreCreate(CFAllocatorRef,CFStringRef,void *,void *);
extern CFPropertyListRef SCDynamicStoreCopyValue(SCDynamicStoreRef,CFStringRef);
static BOOL routed(void) {
    SCDynamicStoreRef sc=SCDynamicStoreCreate(NULL,CFSTR("P1Catalog"),NULL,NULL);
    if(!sc)return NO;
    CFPropertyListRef d=SCDynamicStoreCopyValue(sc,CFSTR("State:/Network/Global/IPv4"));
    CFRelease(sc);
    BOOL ok=NO;
    if(d && CFGetTypeID(d)==CFDictionaryGetTypeID()) {
        CFTypeRef i=CFDictionaryGetValue(d,CFSTR("PrimaryInterface"));
        ok=i && CFEqual(i,CFSTR("en0"));
    }
    if(d)CFRelease(d);
    return ok;
}
static BOOL allowed(void) {
    int state=-1;
    size_t n=sizeof(state);
    return !sysctlbyname("kern.hakios.p1_ui_taken",&state,&n,NULL,0) && n==sizeof(state) && state==0;
}
@interface P1Catalog : NSObject <NSURLSessionDataDelegate,NSXMLParserDelegate>
@property (nonatomic,strong) dispatch_semaphore_t done;
@property (nonatomic,strong) NSMutableData *data;
@property (atomic,strong) NSURLSessionTaskTransactionMetrics *metric;
@property (atomic) NSInteger status,err;
@property (atomic) BOOL header,over;
@property (nonatomic) BOOL document,protocolElement;
@property (nonatomic) NSUInteger depth;
@end
@implementation P1Catalog
- (void)parser:(NSXMLParser *)parser didStartElement:(NSString *)name namespaceURI:(NSString *)uri
        qualifiedName:(NSString *)q attributes:(NSDictionary<NSString *,NSString *> *)attributes {
    (void)parser;(void)q;(void)attributes;
    BOOL itms=[uri isEqualToString:@"http://www.apple.com/itms/"];
    if(self.depth==0)self.document=itms && [name isEqualToString:@"Document"];
    if(self.depth==1 && itms && [name isEqualToString:@"Protocol"])self.protocolElement=YES;
    self.depth++;
}
- (void)parser:(NSXMLParser *)parser didEndElement:(NSString *)name namespaceURI:(NSString *)uri
        qualifiedName:(NSString *)q {
    (void)parser;(void)name;(void)uri;(void)q;
    if(self.depth)self.depth--;
}
- (void)URLSession:(NSURLSession *)s task:(NSURLSessionTask *)t willPerformHTTPRedirection:(NSHTTPURLResponse *)r
        newRequest:(NSURLRequest *)req completionHandler:(void (^)(NSURLRequest *))next {
    (void)s;(void)t;(void)r;(void)req;next(nil);
}
- (void)URLSession:(NSURLSession *)s dataTask:(NSURLSessionDataTask *)t didReceiveData:(NSData *)data {
    (void)s;
    if(data.length>1048576-self.data.length){self.over=YES;[t cancel];return;}
    [self.data appendData:data];
}
- (void)URLSession:(NSURLSession *)s task:(NSURLSessionTask *)t didFinishCollectingMetrics:(NSURLSessionTaskMetrics *)m {
    (void)s;(void)t;
    self.metric=m.transactionMetrics.lastObject;
}
- (void)URLSession:(NSURLSession *)s task:(NSURLSessionTask *)t didCompleteWithError:(NSError *)e {
    (void)s;
    self.err=e?([e.domain isEqualToString:NSURLErrorDomain]?e.code:1):0;
    if([t.response isKindOfClass:NSHTTPURLResponse.class]){
        NSHTTPURLResponse *r=(NSHTTPURLResponse *)t.response;
        self.status=r.statusCode;
        self.header=[r valueForHTTPHeaderField:@"X-Set-Apple-Store-Front"].length>0;
    }
    dispatch_semaphore_signal(self.done);
}
@end
static BOOL sample(unsigned round,unsigned site,NSString *url,BOOL gate) {
    P1Catalog *cb=[P1Catalog new];
    cb.done=dispatch_semaphore_create(0);cb.data=[NSMutableData data];
    NSURLSessionConfiguration *c=[NSURLSessionConfiguration ephemeralSessionConfiguration];
    c.HTTPCookieStorage=nil;c.HTTPShouldSetCookies=NO;c.URLCredentialStorage=nil;c.URLCache=nil;
    c.allowsCellularAccess=NO;c.waitsForConnectivity=NO;
    c.requestCachePolicy=NSURLRequestReloadIgnoringLocalCacheData;
    c.timeoutIntervalForRequest=8;c.timeoutIntervalForResource=12;
    NSURLSession *s=[NSURLSession sessionWithConfiguration:c delegate:cb delegateQueue:nil];
    NSMutableURLRequest *r=[NSMutableURLRequest requestWithURL:[NSURL URLWithString:url]];
    r.HTTPMethod=site<2?@"GET":@"HEAD";r.HTTPShouldHandleCookies=NO;
    NSTimeInterval start=NSProcessInfo.processInfo.systemUptime;
    [[s dataTaskWithRequest:r] resume];
    long timeout=dispatch_semaphore_wait(cb.done,dispatch_time(DISPATCH_TIME_NOW,15*NSEC_PER_SEC));
    [s invalidateAndCancel];
    NSURLSessionTaskTransactionMetrics *m=cb.metric;
    NSUInteger bytes=timeout?0:cb.data.length;
    BOOL plist=NO,json=NO,item=NO,xml=NO;
    if(!timeout && bytes && !cb.over && cb.status==200 && !cb.err) {
        if(site==0) {
            id obj=[NSPropertyListSerialization propertyListWithData:cb.data options:NSPropertyListImmutable format:NULL error:NULL];
            plist=[obj isKindOfClass:NSDictionary.class] && [obj count]>0;
            if(gate) {
                NSXMLParser *p=[[NSXMLParser alloc] initWithData:cb.data];
                p.shouldProcessNamespaces=YES;p.shouldResolveExternalEntities=NO;p.delegate=cb;
                xml=[p parse] && !cb.depth && cb.document && cb.protocolElement;
            }
        }
        id root=[NSJSONSerialization JSONObjectWithData:cb.data options:0 error:NULL];
        json=[root isKindOfClass:NSDictionary.class] && [root count]>0;
        if(site==1 && json && [root[@"results"] isKindOfClass:NSArray.class]) {
            for(id entry in root[@"results"])
                if([entry isKindOfClass:NSDictionary.class] && [entry[@"trackId"] isEqual:@361309726] &&
                    [entry[@"bundleId"] isEqual:@"com.apple.Pages"])item=YES;
        }
    }
    fprintf(stderr,"%s: round=%u site=%u done=%d err=%ld http=%ld bytes=%lu limit=%d dns=%d conn=%d tls=%d response=%d header=%d plist=%d json=%d item=%d ms=%llu\n",
        gate?"P1ready":"P1catalog",round,site,!timeout,(long)cb.err,(long)cb.status,(unsigned long)bytes,cb.over,!!m.domainLookupEndDate,
        !!m.connectEndDate,!!m.secureConnectionEndDate,!!m.responseStartDate,cb.header,plist,json,item,
        (unsigned long long)((NSProcessInfo.processInfo.systemUptime-start)*1000));
    if(gate && !site)fprintf(stderr,"P1bag: round=%u document=%d\n",round,xml);
    return !timeout && !cb.err && cb.status==200 && m.responseStartDate && !cb.over &&
           (site==0?(bytes && cb.header && xml):(site==1 && item && json));
}
#ifdef P1_CATALOG_PRODUCT
#include "catalog-product.inc"
#endif
#ifdef P1_CATALOG_ASYNC
#include "catalog-async.inc"
#endif
int main(int argc,char **argv) {
    @autoreleasepool {
        if(argc!=2)return 2;
        if(!strcmp(argv[1],"path")) {
            NSArray *urls=@[@"https://bag.itunes.apple.com/bag.xml",@"https://itunes.apple.com/lookup?id=361309726",
              @"https://apps.apple.com/",@"https://idmsa.apple.com/",@"https://www.apple.com/"];
            fprintf(stderr,"P1catalog: waiting sites=5 rounds=3\n");
            for(unsigned round=0;round<3;round++){
                for(unsigned i=0;i<180 && !routed();i++)sleep(1);
                for(unsigned i=0;i<urls.count;i++)@autoreleasepool {
                    if(!routed()){fprintf(stderr,"P1catalog: lost round=%u site=%u\n",round,i);break;}
                    sample(round,i,urls[i],NO);
                }
                if(round!=2)sleep(21);
            }
            fprintf(stderr,"P1catalog: path-end\n");return 0;
        }
        if(!strcmp(argv[1],"open")){
            for(unsigned i=0;i<120 && allowed() && !routed();i++)sleep(1);
#ifdef P1_CATALOG_PRODUCT
            if (!p1_catalog_ready(0))return 3;
#endif
            BOOL net=routed(),guard=allowed();
            fprintf(stderr,"P1catalog: open guard=%d en0=%d\n",guard,net);
            if(!net || !guard)return 3;
            execl("/redwood/bin/battery_test","/redwood/bin/battery_test","open",
                  "itms-apps://apps.apple.com/app/id361309726",(char *)0);
            return 4;
        }
        if(!strcmp(argv[1],"account")){
            // Only open the OS Settings pane. No credential fields, taps or account APIs.
            BOOL net=routed(),guard=allowed();
            fprintf(stderr,"P1catalog: settings guard=%d en0=%d\n",guard,net);
            if(!guard || !net)return 3;
            execl("/redwood/bin/battery_test","/redwood/bin/battery_test","open",
                  "prefs:root=APPLE_ACCOUNT",(char *)0);
            return 4;
        }
        if(!strcmp(argv[1],"storefront")){
            if(!allowed() || !routed())return 3;
            fprintf(stderr,"P1catalog: storefront-start\n");
#ifdef P1_CATALOG_ASYNC
            if (!p1_catalog_ready(1))return 3;
            return p1_catalog_async();
#else
            SKStorefront *sf=[SKPaymentQueue defaultQueue].storefront;
            fprintf(stderr,"P1catalog: storefront present=%d region=%d identifier=%d\n",
                    sf!=nil,sf.countryCode.length==3,sf.identifier.length>0);
#ifdef P1_CATALOG_PRODUCT
            if (!p1_catalog_ready(1))return 3;
            return p1_catalog_product();
#endif
            return 0;
#endif
        }
    }
    return 2;
}
