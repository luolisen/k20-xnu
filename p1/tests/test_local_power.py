"""Compile the XNU shutdown gate with fake drivers, then exercise its real loader ABI."""
from pathlib import Path
import unittest,subprocess,tempfile,os,re
P1=Path(__file__).resolve().parents[1]
WORK=Path(os.environ.get('K20_WORK','/Volumes/ExStorage/k20-xnu-p1'))
ROOT=WORK/'src/raphael'
MU=WORK/'src/helium/Mu-Silicium'
class LocalPower(unittest.TestCase):
    def test_efi_values(self):
        s=(MU/'Mu_Basecore/MdePkg/Include/Uefi/UefiMultiPhase.h').read_text()
        modes=re.findall(r'^\s*(EfiReset\w+)\s*,?\s*$',s,re.M)
        self.assertEqual(modes[:3],['EfiResetCold','EfiResetWarm','EfiResetShutdown'])
        self.assertIn('ARM_SMC_ID_PSCI_SYSTEM_OFF',(MU/'Mu_Basecore/ArmPkg/Library/ArmPsciResetSystemLib/ArmPsciResetSystemLib.c').read_text())
        build=(WORK/'logs/uefi-DEBUG.log').read_text(errors='replace')
        for x in ('ArmPsciResetSystemLib.c','ResetSystemRuntimeDxe.efi'):self.assertIn(x,build)
        src=(ROOT/'xnuloader/loader.c').read_text()
        self.assertIn('stp x2, x3, [x10, #232]',src)
        self.assertIn('p1_reset_type(reason,loader_ctx[CTX_ESR],clean,p1_usb_stop,installed)',src)
        self.assertIn('if (USB==NULL) return;', (ROOT/'xnuloader/computer-link-debug-poll.inc').read_text())
        k=(ROOT/'kernel/bsd/kern/kern_shutdown.c').read_text()
        self.assertTrue(k.index('p1_local_shutdown=p1_shutdown_begin();')<k.index('vfs_unmountall(FALSE)')<k.index('if (p1_local_shutdown) p1_shutdown_commit')<k.index('host_reboot(host_priv_self()'))
    def test_host_and_local(self):
        src=(ROOT/'kernel/osfmk/arm64/loader_return.c').read_text()
        code=src[src.index('bool\np1_shutdown_begin(void)'):src.index('/* A mounted persistent data volume must leave')]
        body=r'''
#include <stdint.h>
#include <stdio.h>
#include <stdbool.h>
#include <assert.h>
#include <string.h>
#include "p1-power.h"
static uint64_t p1_power_return;
static bool p1_stop_from_usb;
static char *volume;
static unsigned bus,drain;
static int PE_parse_boot_argn(const char *s,void *p,int n) {
    if(!strcmp(s,"var_hfs")){
        if(!volume)return 0;
        assert(n>=(int)strlen(volume));strcpy(p,volume);return 1;
    }
    assert(!strcmp(s,"p1_bus")&&n==4);
    *(unsigned *)p=bus;return bus!=0;
}
static void raphael_touch_stop(void){assert(drain++==0);}
static void hakios_raphael_front_stop(void){assert(drain++==1);}
static void hakios_wifi_stop(void){assert(drain++==2);}
static void hakios_adsp_stop(void){assert(drain++==3);}
static void hakios_mpss_stop(void){assert(drain++==4);}
''' + code + r'''
int main(void){
    assert(!p1_shutdown_begin()&&!drain);
    volume="wrong";assert(!p1_shutdown_begin()&&!drain);
    volume="md2";assert(!p1_shutdown_begin()&&drain==5);
    volume="ufs_darwin_data";
    for(bus=0;bus<7;bus++){
        drain=0;assert(p1_shutdown_begin()==(bus==3||bus==4));assert(drain==5);
    }
    for(int f=0;f<64;f++) {
        p1_stop_from_usb=f&1;int halt=(f>>1)&1;
        p1_shutdown_commit(halt);
        int clean=(f>>2)&1,installed=(f>>3)&1,usb=(f>>4)&1,reason=(f>>5)&1;
        int result=p1_reset_type(reason,p1_power_return,clean,usb,installed);
        int should=clean&&installed&&!usb&&!reason&&!p1_stop_from_usb?(halt?2:0):-1;
        assert(result==should);
        assert(p1_reset_type(reason,0,clean,usb,installed)==-1);
        assert(p1_reset_type(2,P1_RESET_COLD,clean,usb,installed)==-1);
        assert(p1_reset_type(reason,p1_power_return^1,clean,usb,installed)==-1);
    }
}
'''
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/'power'
            subprocess.run(['clang','-std=c11','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-fno-sanitize-recover=all','-I',P1/'src','-x','c','-','-o',out],input=body.encode(),check=True)
            subprocess.run([out],check=True,stdout=subprocess.DEVNULL)
if __name__=='__main__':unittest.main()
