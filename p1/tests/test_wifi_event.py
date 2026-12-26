"""20F66 parser compatibility, delivery boundaries and invalid inputs."""
import sys,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import wifi_event as w

class Signal(unittest.TestCase):
    def test_encoder(self):
        frames=w.vectors()
        self.assertEqual(len(frames),127)
        for i,frame in enumerate(frames):
            self.assertEqual(int.from_bytes(frame[4:8],'little',signed=True),i-127)
            self.assertEqual(frame[0],1)
    def test_actual_consumer(self):
        if not w.WIFID.is_file() or not w.IO.is_file():self.skipTest('20F66 images unavailable')
        emulator=w.Replay(w.hall_replay.engine(),*w.verify_inputs())
        b=w.vectors()[62]
        self.assertEqual(emulator.run(b)[2][0],-65)
        self.assertEqual(emulator.run(b[:-1]),(0,{},None))
        self.assertEqual(emulator.run(b,interface=b'en1'),(0,{},None))
        self.assertEqual(emulator.run(b,False),(0,{},None))
        self.assertEqual(emulator.run(b'\0'+b[1:])[2],None)
        self.assertEqual(emulator.run(b)[1]['RSSI'],-65)
