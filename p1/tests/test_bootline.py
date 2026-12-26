"""Reproduce the real truncation boundary and validate exact arguments in the host and EFI paths."""
import json,sys,subprocess,tempfile,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import bootline as bl
from pack_ram import S,unpack_xnup
from snapshot import PRIVATE
import store_candidate as candidate

class BootLine(unittest.TestCase):
    def test_size(self):
        stub='ufs=2 battery=1 cpus=7 '
        args=stub.ljust(520,'x')
        self.assertEqual(bl.require(args)['remaining'],0)
        self.assertEqual(bl.planned(args,display=True)['prefix'],124)
        for bad in (args+'y',stub+'ufs_shared_pa=0x1234',stub+'\0x',stub+'\ny'):
            with self.assertRaises(RuntimeError):bl.require(bad)
        with self.assertRaises(RuntimeError):bl.require(args,display=True)
        self.assertEqual(bl.planned('cpus=1 ufs=0')['prefix'],17)
        self.assertEqual(bl.planned('rd=md0 ufs=0')['prefix'],17)
    def test_loader_loop(self):
        src=(S/'xnuloader/loader.c').read_text()
        self.assertIn('#define BOOT_LINE_LENGTH 608\n',src)
        self.assertEqual(src.count('/* Runtime mailboxes change the prefix length.'),1)
        loop=src[src.index('/* Runtime mailboxes change the prefix length.'):].split('/* --- device tree',1)[0]
        code='''#include <string.h>
#include <assert.h>
#define print(...) ((void)0)
struct boot { char commandLine[608]; };
static int append(struct boot *ba,unsigned n,const char *s) {
    struct {const char *cmdline;} pi={s};
''' + loop + '''
    return 1;
}
int main(void) {
    for(unsigned prefix=17;prefix<=124;++prefix) {
        for(int extra=-2;extra<=2;++extra) {
            struct boot b;
            char s[610];
            memset(&b,'p',sizeof(b));
            memset(s,'x',sizeof(s));
            s[607-prefix+extra]=0;
            assert(append(&b,prefix,s)==(extra<=0));
            if(extra<=0)assert(strlen(b.commandLine)==607u+extra && !strcmp(b.commandLine+prefix,s));
        }
    }
}'''
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'loader'
            subprocess.run(['clang','-xc','-','-std=c11','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                        '-fno-sanitize-recover=all','-o',out],input=code,text=True,check=True)
            subprocess.run([out],check=True)
    def test_installed_and_failed(self):
        r=PRIVATE/'runs/20261220T164337Z'
        if not (r/'kernel.log').is_file():self.skipTest('requires private failed run')
        raw=(r/'kernel.log').read_bytes()
        old=unpack_xnup((r/'ios.xnup').read_bytes())['cmdline'].rstrip(b'\0').decode('ascii')
        self.assertEqual(bl.planned(old)['remaining'],-2)
        self.assertIn(b'/dev/ufs_darwin_da unavailable',raw)
        with self.assertRaises(RuntimeError):bl.observed(old,raw)
        new=candidate.args_for(Path('root-store.apfs'),rear_warmup=4,handset_av=True)
        self.assertEqual(old.replace(' wifi_wait=10 ',' '),new)
        self.assertEqual(bl.require(new)['remaining'],11)
        wifi=(S/'kernel/bsd/dev/hakios.wifi.c').read_text()
        start=wifi.split('static bool\nstep_start(void)\n{',1)[1].split('PE_parse_boot_argn("wifi_wait"',1)[0]
        self.assertIn('wait_seconds = 10;',start)
        p=PRIVATE/'store/20261220T060914Z/args.txt'
        actual=(PRIVATE/'runs/20261220T164209Z/kernel.log').read_bytes()
        self.assertTrue(bl.observed(p.read_text().strip(),actual)['complete'])
