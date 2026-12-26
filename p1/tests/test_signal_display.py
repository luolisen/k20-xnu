"""Exercise the actual SpringBoard status-item update with stubbed NAS and UI."""
from pathlib import Path
import os,subprocess,tempfile,unittest
S=Path(os.environ.get('K20_WORK','/Volumes/ExStorage/k20-xnu-p1'))/'src/raphael'
PRE=r'''
#include <assert.h>
#include <string.h>
typedef void *id,*SEL;
typedef int BOOL;
static int link,reg,levels,dbm_value,sets,last,inherited;
static int sysctl_int(const char *s){
    if (strstr(s,"_up"))return link;
    if (strstr(s,"_registered"))return reg;
    if (strstr(s,"_bars"))return levels;
    if (strstr(s,"_dbm"))return dbm_value;
    assert(0);
}
static void say(const char *s,...){(void)s;}
static void objc_msgSend(id a,SEL sel,long i,int yes){assert(yes);}
#define YES 1
#define sel_registerName(x) ((SEL)0)
static void orig(id a,SEL b,long c,void *d,id e,void *f,void *g){inherited++;}
static void bar(void *b,void *d,int v){sets++;last=v;}
'''
POST=r'''
int main(void){
    assert(p1_service_item==-1 && p1_signal_item==-1);
    original_update_signal_item=orig;
    struct block_layout fn={.invoke=(void (*)(void *,...))bar};
    for(link=-1;link<3;link++)for(reg=-1;reg<3;reg++)
    for(levels=-1;levels<=5;levels++)for(dbm_value=-160;dbm_value<=0;dbm_value+=10){
        int valid=link==1 && reg==1 && levels>0 && levels<=4 && dbm_value>=-150 && dbm_value<=-30;
        inherited=sets=0;last=-1;
        p1_signal_item=-1;p1_primary_refresh=0;
        update_signal_item(&fn,0,4,&fn,0,0,&fn);
        assert(sets==0 && p1_signal_item==-1);
        inherited=0;p1_primary_refresh=1;
        update_signal_item(&fn,0,4,&fn,0,0,&fn);
        p1_primary_refresh=0;
        assert(inherited==1 && sets==valid && last==(valid?levels:-1));
        update_signal_item(&fn,0,5,&fn,0,0,&fn);
        update_signal_item(&fn,0,4,&fn,0,0,0);
        update_signal_item(&fn,0,4,0,0,0,&fn);
        assert(inherited==4 && sets==valid && p1_signal_item==4);
    }
}
'''
class SignalTest(unittest.TestCase):
    def test_only_registered_samples_are_published(self):
        text=(S/'userland/src/inject_sb.c').read_text()
        body=text[text.index('static void (*original_update_signal_item)'):text.index('static void (*original_update_service_item)')]
        with tempfile.TemporaryDirectory() as temp:
            exe=Path(temp)/'bars'
            subprocess.run(['clang','-std=c11','-fsanitize=address,undefined','-Wall','-Werror','-x','c','-','-o',exe],input=(PRE+body+POST).encode(),check=True)
            subprocess.run([exe],check=True)
