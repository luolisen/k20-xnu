/* Read only the advertised RSN suites of an explicitly named test WLAN.
 * The caller supplies no secret. Never print SSIDs, BSSIDs or raw IEs. */
#import <CoreWLAN/CoreWLAN.h>
#import <Foundation/Foundation.h>

static unsigned le16(const uint8_t *p) { return p[0] | ((unsigned)p[1] << 8); }
static int suite(const uint8_t *s) {
    return s[0]==0 && s[1]==15 && s[2]==172 ? s[3] : -1;
}
static NSDictionary *rsn(NSData *data) {
    const uint8_t *p = data.bytes;
    NSUInteger left = data.length;
    NSDictionary *out=nil;
    while(left) {
        if(left<2 || left<2u+p[1])return nil;
        NSUInteger n=p[1];const uint8_t *v=p+2;
        uint8_t tag=p[0];left-=2+n;p+=2+n;
        if(tag!=48)continue;
        if(out || n<8 || le16(v)!=1 || suite(v+2)<0)return nil;
        int g=suite(v+2);v+=6;n-=6;
        NSMutableArray *lists=[NSMutableArray array];
        for(int list=0;list<2;list++) {
            if(n<2)return nil;
            unsigned count=le16(v);v+=2;n-=2;
            if(!count || count>n/4)return nil;
            NSMutableArray *types=[NSMutableArray array];
            for(unsigned i=0;i<count;i++,v+=4,n-=4)[types addObject:@(suite(v))];
            [lists addObject:types];
        }
        if(n==1)return nil;
        out=@{@"group":@(g),@"pairwise":lists[0],@"akm":lists[1]};
    }
    return out;
}
int main(void) {
    @autoreleasepool {
        NSData *bytes=[NSFileHandle.fileHandleWithStandardInput readDataToEndOfFile];
        if(bytes.length<1 || bytes.length>32)return 2;
        CWInterface *iface=CWWiFiClient.sharedWiFiClient.interface;
        if(!iface || !iface.powerOn)return 3;
        NSError *err=nil;
        NSSet<CWNetwork *> *nets=[iface scanForNetworksWithSSID:bytes error:&err];
        if(!nets || err){fprintf(stderr,"targeted scan failed, error=%ld\n",(long)err.code);return 4;}
        NSMutableArray *observations=[NSMutableArray array], *unverified=[NSMutableArray array];
        unsigned redacted=0,missing=0;
        for(CWNetwork *net in nets) {
            NSData *idData=net.ssidData;
            if(!idData)redacted++;
            if(idData && ![idData isEqual:bytes])continue;
            NSDictionary *item=rsn(net.informationElementData);
            if(!item){missing++;continue;}
            [(idData?observations:unverified) addObject:@{@"channel":@(net.wlanChannel.channelNumber),@"dbm":@(net.rssiValue),@"rsn":item}];
        }
        NSData *json=[NSJSONSerialization dataWithJSONObject:@{@"matched":observations,@"unverified":unverified,@"identity_unavailable":@(redacted),
            @"rsn_unavailable":@(missing)} options:NSJSONWritingSortedKeys error:&err];
        if(!json || err)return 5;
        fwrite(json.bytes,1,json.length,stdout);putchar('\n');
        return observations.count?0:6;
    }
}
