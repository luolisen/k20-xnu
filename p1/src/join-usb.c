/* Launched only by the RAM monitor while it owns the USB lock. The only
 * command carrying user input is sent after two exact read-only replies. */
#include <libusb.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "p1-join.h"
static int send_and_expect(libusb_device_handle *h,const char *cmd,const char *want)
{
    unsigned char reply[1024]={0};
    int n=0;
    if(libusb_bulk_transfer(h,1,(unsigned char *)cmd,(int)strlen(cmd),&n,3000) || n!=(int)strlen(cmd))return 0;
    if(libusb_bulk_transfer(h,0x81,reply,sizeof reply,&n,3000))return 0;
    return n==(int)strlen(want) && memcmp(reply,want,(size_t)n)==0;
}
static int identify(libusb_device_handle *h)
{
    struct libusb_device_descriptor desc;
    unsigned char s[64]={0};
    if(libusb_get_device_descriptor(libusb_get_device(h),&desc))return 0;
    if(libusb_get_string_descriptor_ascii(h,desc.iSerialNumber,s,sizeof s)!=9 || memcmp(s,"xnuloader",9))return 0;
    struct libusb_config_descriptor *cfg=NULL;
    if(libusb_get_active_config_descriptor(libusb_get_device(h),&cfg))return 0;
    int ok=cfg->bNumInterfaces==1 && cfg->interface[0].num_altsetting==1;
    if(ok){
        const struct libusb_interface_descriptor *a=cfg->interface[0].altsetting;
        ok=a->bInterfaceNumber==0 && a->bInterfaceClass==255 && a->bInterfaceSubClass==0x42 &&
            a->bInterfaceProtocol==3 && a->bNumEndpoints==2 &&
            a->endpoint[0].bEndpointAddress==0x81 && a->endpoint[1].bEndpointAddress==1 &&
            (a->endpoint[0].bmAttributes&3)==2 && (a->endpoint[1].bmAttributes&3)==2;
    }
    libusb_free_config_descriptor(cfg);
    return ok;
}
int main(void)
{
    char cmd[128]="oem p1join ";
    size_t offset=strlen(cmd),n=fread(cmd+offset,1,sizeof(cmd)-offset-1,stdin);
    uint8_t test[P1_JOIN_BYTES]={P1_JOIN_READY};
    int rc=1;
    libusb_device_handle *h=NULL;
    libusb_context *ctx=NULL;
    if(ferror(stdin)||!feof(stdin)||n!=strlen(cmd+offset)||!p1_join_pack(test,cmd+offset))goto out;
    p1_join_clear(test,sizeof test);
    rc=2;
    if(libusb_init(&ctx))goto out;
    h=libusb_open_device_with_vid_pid(ctx,0x18d1,0xd00d);
    if(!h || !identify(h))goto out;
    rc=3;
    if(libusb_claim_interface(h,0))goto out;
    rc=4;
    if(send_and_expect(h,"getvar:product","OKAYxnuloader") && send_and_expect(h,"getvar:p1join","OKAYready"))
        rc=send_and_expect(h,cmd,"OKAYqueued")?0:5;
    libusb_release_interface(h,0);
out:
    p1_join_clear(test,sizeof test);
    p1_join_clear(cmd,sizeof cmd);
    if(h)libusb_close(h);
    if(ctx)libusb_exit(ctx);
    return rc;
}
