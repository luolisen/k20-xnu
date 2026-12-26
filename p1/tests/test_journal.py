"""Use a known-good RAM HFSX return. Mutations are made only in host RAM."""
import unittest,sys,struct,subprocess,tempfile,os
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import shadow_volume as sh
from store_layout import board_layout
class Journal(unittest.TestCase):
    def test_real_journal_and_damage(self):
        n=board_layout().sectors
        with sh.open_for_analysis(2) as f:
            rows=sh.indices(f,n)
            def read(k):
                f.seek(sh.SKIP+rows.index(k)*4096);return bytearray(f.read(4096))
            head=read(0);tail=read(n-1)
            jib=struct.unpack_from('>I',head,1036)[0]
            info=read(jib);offset=struct.unpack_from('>Q',info,36)[0]//4096
            j=read(offset)
        self.assertEqual(head[1032:1036],b'HFSJ')
        self.assertEqual(struct.unpack_from('<Q',j,8),struct.unpack_from('<Q',j,16))
        self.assertEqual(offset,jib+1)
        code=r'''
#define main old_main
#include "loader-bus.c"
#undef main
#define P1_UEFI_STORE 1
static uint32_t p1_be32(const uint8_t *p){
    return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];
}
#include "p1-store.inc"
static uint8_t buf[4][4096];
static uint64_t n,jib;
static int missing=-1;
static int rd(uint64_t block,uint32_t count,void *p){
    assert(count==1&&block>=P1_STORE_FIRST&&block<P1_STORE_FIRST+n);
    uint64_t k=block-P1_STORE_FIRST;
    int i=k==0?0:k==n-1?1:k==jib?2:k==jib+1?3:-1;
    assert(i>=0);
    if(missing==i)return 0;
    memcpy(p,buf[i],4096);return 1;
}
static int wr(uint64_t a,uint32_t b,void *p){(void)a;(void)b;(void)p;abort();}
static int sync_cb(void){abort();}
int main(void) {
    assert(fread(buf,1,sizeof(buf),stdin)==sizeof(buf));
    n=p1_be32(buf[0]+1024+44);jib=p1_be32(buf[0]+1024+12);
    struct p1_io io={P1_STORE_FIRST+P1_STORE_TRAILER+n,P1_STORE_DEVICE,rd,wr,sync_cb};
    assert(p1_store_headers(&io,1)&&!p1_journal_state(&io,n));
    buf[0][1030]^=1;
    assert(!p1_store_headers(&io,1)&&p1_journal_state(&io,n)==1);
    for(missing=0;missing<4;missing++)assert(!p1_journal_state(&io,n));
    missing=-1;
    int flips[][2]={{0,1024},{0,1028+2},{0,1032},{0,1039},{0,1128},{1,3072},{1,3078},{1,3119},
                    {2,3},{2,36},{2,44},{3,0},{3,4},{3,8},{3,12},{3,16},{3,36},{3,40}};
    for(size_t i=0;i<sizeof(flips)/sizeof(*flips);i++){
        uint8_t *p=&buf[flips[i][0]][flips[i][1]];
        *p^=0x40;assert(!p1_journal_state(&io,n));*p^=0x40;
    }
    uint64_t start;memcpy(&start,buf[3]+8,8);start=start==4096?8192:4096;
    memcpy(buf[3]+8,&start,8);
    uint32_t c=p1_journal_sum(buf[3]);memcpy(buf[3]+36,&c,4);
    assert(p1_journal_state(&io,n)==2);
    block_shared.parts=1;
    buf[0][1030]|=0x40;assert(!p1_store_publish(io));buf[0][1030]&=~0x40;
    assert(!p1_store.armed&&p1_store_publish(io));
    assert(!p1_store_headers(&io,1));
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as d:
            exe=Path(d)/'journal'
            subprocess.run(['cc','-std=c11','-I',P1/'src','-I',P1/'tests','-fno-sanitize-recover=all','-fsanitize=address,undefined',
                            '-include','stdlib.h','-Wno-return-type','-x','c','-','-o',exe],input=code.encode(),check=True)
            subprocess.run([exe],input=head+tail+info+j,check=True)
if __name__=='__main__':unittest.main()
