import re,subprocess,sys,tempfile,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import wifi_width as width
from pack_ram import S

class Width(unittest.TestCase):
    def test_matrix(self):
        self.assertEqual(width.exercise()['cases'],5979)
    def sanitizer(self,source):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            if isinstance(source,str):
                c=d/'unit.c';c.write_text(source)
            else:c=source
            subprocess.run(['clang','-O1','-Wall','-Wextra','-Werror','-std=c11','-fsanitize=address,undefined',
                 '-fno-sanitize-recover=all','-I',P1/'src','-idirafter',S/'kernel/bsd',c,'-o',d/'run'],check=True)
            subprocess.run([d/'run'],check=True)
    def test_rsn(self):
        self.sanitizer(P1/'tests/rsn_audit.c')
    def test_htt(self):
        folder=S/'xnu-deps/build/ath10k/linux/ath10k'
        enum=(folder/'htt.h').read_text()
        for i,key in enumerate(('OK','DISCARD','NO_ACK','POSTPONE')):
            self.assertRegex(enum,r'HTT_DATA_TX_STATUS_'+key+r'\s*=\s*'+str(i)+r'\b')
        self.assertEqual((folder/'htt_tx.c').read_text().count('lx_os_htt_depth(htt->num_pending_tx, htt->max_num_pending_tx);'),2)
        self.assertIn('lx_os_htt_outcome(status, msdu_count);',(folder/'htt_rx.c').read_text())
        src=(S/'kernel/bsd/dev/hakios.net.c').read_text()
        core=src[src.index('static uint32_t p1_htt_status'):src.index('static void\np1_htt_totals(')]
        self.sanitizer('''#include <stdint.h>
#include <assert.h>
static int p1_join_slot;
'''+core+'''
int main(void){
    lx_os_htt_outcome(0,100); lx_os_htt_depth(101,200);
    assert(!p1_htt_status[0] && !p1_htt_depth);
    p1_join_slot=1;
    for(unsigned i=0;i<256;i++) lx_os_htt_outcome(i,i+1);
    for(unsigned i=0;i<4;i++) assert(p1_htt_status[i]==i+1);
    assert(p1_htt_status[4]==256*257/2-10);
    for(int i=0;i<=1024;i++) lx_os_htt_depth(i,1024);
    for(int i=1024;i>=0;i--) lx_os_htt_depth(i,1024);
    lx_os_htt_depth(-1,1); lx_os_htt_depth(0,0); lx_os_htt_depth(3,2);
    assert(p1_htt_invalid==3 && !p1_htt_depth && p1_htt_peak==1024 && p1_htt_limit==1024);
}
''')
