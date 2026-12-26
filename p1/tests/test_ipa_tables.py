"""Run the kernel's actual channel lifecycle, command encoder and verifier on simulated MMIO."""
import os,sys,subprocess,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import ipa_tables
DEV=Path(os.environ.get('K20_WORK','/Volumes/ExStorage/k20-xnu-p1'))/'src/raphael/kernel/bsd/dev'
class Tables(unittest.TestCase):
    def test_fixed_source(self):
        facts=ipa_tables.references()
        self.assertEqual(facts['filter_bitmap'],0x79e)
        self.assertEqual(facts['filter_words'],9)
    def test_historical_rejection(self):
        row='p1ring: rejected ch=4 id=4 code=2 type=35 bytes=1'
        r=ipa_tables.evidence(row+'\n'+row)
        self.assertEqual(r['ring_events'],[dict(accepted=False,ch=4,id=4,code=2,type=35,length=1,pointer_match=None,seq=None)])
        self.assertFalse(r['complete'])
    def test_pipeline(self):
        src=(DEV/'hakios.ipa.c').read_text()
        def take(a,b):
            i=src.index(a);return src[i:src.index(b,i)]
        h=Path(__file__).with_name('ipa-data.c').read_text()
        code=h.replace('/* DEFINITIONS */',
             take('#define GSI_PHYS_DEFAULT','static inline uint32_t\nipa_rd')+
             take('#define GSI_CH_ALLOCATE','/* One page')+
             take('struct tre {','static bool\nchannel_memory').replace('extern void hakios_tl(const char *, ...) __printflike(1,2);',''))
        code=code.replace('/* PIPELINE */',take('static void\ngsi_error','#define P1_IPA_BARRIER')+
                          '\n#define P1_IPA_BARRIER() ((void)0)\n#include "p1-ipa-data.inc"\n')
        with tempfile.TemporaryDirectory() as d:
            exe=Path(d)/'tables'
            subprocess.run(['clang','-std=c11','-O1','-Wall','-Wno-format','-Wno-unused-function',
                 '-fsanitize=address,undefined','-fno-sanitize-recover=all','-I',DEV,'-x','c','-','-o',exe],
                 input=code,text=True,check=True)
            for fail in [0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,
                         *range(30,49),*range(50,69),*range(70,75),*range(80,85),*range(90,95),
                         *range(100,105),*range(110,114),*(b+n for b in (120,130,140,150,160) for n in range(5))]:
                with self.subTest(failure=fail):
                    output=subprocess.check_output([exe,str(fail)],text=True)
                    if fail==0:
                        ok=output+'p1gsi: complete and SMMU fault-free\n'
                        self.assertTrue(ipa_tables.evidence(ok+ok)['complete'])
                        for bad in ['matched=340','guards=20','events=5','wan_tx=0','masks=1',
                                    'type=35','ptr_match=1','bytes=1','seq=4','start index=0','isolated tables=1','SRAM restored=340']:
                            self.assertFalse(ipa_tables.evidence(ok.replace(bad,'x'))['complete'],bad)
                    else:self.assertFalse(ipa_tables.evidence(output)['complete'])
