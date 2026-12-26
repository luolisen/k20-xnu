from pathlib import Path
import json,sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from settings_inputs import name_evidence

CAP='p1name: framework=1 read=1 write=1 ramfs=1 grant=1\n'
OP='p1name: created=1 name=1 local=1 committed=1 applied=1\n'
ROWS=['p1name: sample=%d computer=%d host=%d assigned=%d model=1\n'%(i,v,v,v)
      for i,v in enumerate([0,0,2,2,2,2])]
LOG=CAP+''.join(ROWS[:2])+OP+''.join(ROWS[2:])

class DeviceName(unittest.TestCase):
    def test_overlap_and_privacy(self):
        r=name_evidence(LOG+'private user text\n'+LOG)
        self.assertEqual(len(r['samples']),6)
        self.assertNotIn('private',json.dumps(r))
        self.assertTrue(r['initialization_applied'] and r['sc_readback'] and r['assigned_readback'])
    def test_fail_closed(self):
        for src in [LOG.replace('ramfs=1','ramfs=0'),LOG.replace('grant=1','grant=0'),
                    LOG.replace('committed=1','committed=0'),LOG.replace('applied=1','applied=0'),
                    LOG.replace(ROWS[1],''),LOG.replace('host=0','host=1'),LOG+'p1name: framework=0\n',
                    LOG+ROWS[4].replace('computer=2','computer=0'),LOG+OP.replace('local=1','local=0'),
                    CAP, '']:
            r=name_evidence(src)
            self.assertFalse(r['initialization_applied'] or r['sc_readback'] or r['assigned_readback'])
    def test_sc_and_gestalt_are_independent(self):
        r=name_evidence(LOG.replace('assigned=2','assigned=0'))
        self.assertTrue(r['sc_readback'])
        self.assertFalse(r['assigned_readback'])
    def test_model_fallback_requires_both_empty_observations(self):
        s=LOG.replace('assigned=0','assigned=1')
        checks=['p1name: check=%d fallback=1 empty=%d\n'%(i,i<2) for i in range(6)]
        self.assertTrue(name_evidence(s+''.join(checks))['sc_readback'])
        for t in [s,s+''.join(checks[1:]),s+''.join(checks).replace('fallback=1','fallback=0',1),
                  s+''.join(checks).replace('empty=1','empty=0',1)]:
            self.assertFalse(name_evidence(t)['initialization_applied'])
    def test_new_process_and_preexisting_conflict(self):
        audit='p1name: locked=1 valid=1 computer=0 host=0 eligible=1\np1name: unlocked=1\n'
        fresh='p1name: fresh valid=1 computer=2 host=2 dynamic=0 local=0 assigned=1\n'
        doc=name_evidence(LOG+audit+fresh)
        self.assertTrue(doc['preferences_readback'] and doc['initialization_applied'])
        self.assertFalse(name_evidence(LOG+audit.replace('host=0','host=1')+fresh)['initialization_applied'])
        self.assertFalse(name_evidence(LOG+audit.replace('unlocked=1','unlocked=0')+fresh)['initialization_applied'])
        self.assertFalse(name_evidence(LOG+audit+fresh+fresh.replace('host=2','host=0'))['preferences_readback'])

class NameProfile(unittest.TestCase):
    def test_store_and_shadow_gate(self):
        import subprocess,tempfile
        p=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as folder:
            exe=Path(folder)/'profile'
            subprocess.run(['clang','-O1','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                '-fno-sanitize-recover=all','-I',p/'src',p/'tests/name-profile.c','-o',exe],check=True)
            subprocess.run([exe],check=True)
