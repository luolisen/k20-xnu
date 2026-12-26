"""Defer a host-requested stop while the installed phone is using the camera."""
import re
from camera_cycles import LIVE,HEAD,RING

# Only live USB snapshots are used. The final log reprints old kernel messages.
EVENTS=re.compile(rb'raphael-(?P<side>camera|front): session=(?P<sensor>\d+) (?P<state>start=1|end ok=1 stopped=1 cleanup=1)\b|'
                  rb'hakios: camera: (?:stream: frames begin|'
                  rb'Raphael stream start accepted: id=(?P<accepted>[1-9]\d*) graph=[01](?=\s|$)|'
                  rb'Raphael stream stop complete: \d+\.\d+ ms, worker-joined=1(?: id=(?P<joined>[1-9]\d*))?(?=\r?\n|$)|'
                  rb'Raphael frame timing: [^\r\n]*graph=1 delivered=\d+)')
ACTIVITY=re.compile(rb'\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3,6}[^\r\n]{0,190}'
                    rb'(?:\[TouchEvents\] contact \d+ presence: (?:touching|none)|'
                    rb'com\.apple\.camera\[[^\r\n]{0,120}Successfully spawned Camera\[\d+\])')

class StopGuard:
    """Require two fresh reads with an idle stream and no new contact or launch."""
    def __init__(self):
        self._stream=False
        self._previous=b''
        self._head=b''
        self.sensors=set()
        self.workers=set()
        self.last=None
        self.quiet=None
        self.contacts=set()

    @property
    def busy(self):
        return self._stream or bool(self.sensors or self.workers)

    def _updates(self,raw):
        _,marker,now=raw.partition(LIVE)
        if not marker:
            yield raw
            return
        old=self._previous
        self._previous=now
        head=now[:HEAD]
        repeat=len(head)==HEAD and head==self._head
        if len(head)==HEAD:self._head=head
        # Include a partial last line on the next poll. A numbered join
        # truncated inside its ID must never release a different worker.
        end=now.rfind(b'\n')+1
        if old and now.startswith(old):
            yield now[old.rfind(b'\n')+1:end]
            return
        if len(now)==HEAD+RING:
            tail=now[HEAD:]
            if repeat and len(old)>=4096:
                anchor=old[-4096:]
                pos=tail.find(anchor)
                n=pos+len(anchor)
                if pos>=0 and tail.find(anchor,pos+1)<0 and tail[:n]==old[-n:]:
                    yield tail[tail.rfind(b'\n',0,n)+1:max(0,end-HEAD)]
                    return
            # No proven overlap. The fixed header can contain a warmup
            # start whose matching shutdown has rotated off the live tail.
            # Never splice the two regions or reset state on lost history.
            if not repeat:yield head[:head.rfind(b'\n')+1]
            yield now[HEAD:end]
            return
        yield now[:end]

    def observe(self,raw):
        for part in self._updates(raw):self._observe(part)

    def _observe(self,raw):
        for m in EVENTS.finditer(raw):
            if m['sensor']:
                key=(b'front-' if m['side']==b'front' else b'')+m['sensor']
                if m['state']==b'start=1':self.sensors.add(key)
                else:
                    self.sensors.discard(key)
                    self._stream=False
            elif m['accepted']:
                self.workers.add(m['accepted'])
            elif b'worker-joined=1' in m[0]:
                if m['joined']:self.workers.discard(m['joined'])
                self._stream=False
            else:self._stream=True
        last=None
        for m in ACTIVITY.finditer(raw):
            last=m[0]
            c=re.search(rb'contact (\d+) presence: (touching|none)',last)
            if c:
                if c[2]==b'touching':self.contacts.add(c[1])
                else:self.contacts.discard(c[1])
        active=last is not None and last!=self.last
        if last is not None:self.last=last
        if active or self.busy or self.contacts:self.quiet=None

    def ready(self,raw,now):
        self.observe(raw)
        if not raw or self.busy or self.contacts:
            self.quiet=None
            return False
        if self.quiet is None or now<self.quiet:
            self.quiet=now
            return False
        return now-self.quiet>=4
