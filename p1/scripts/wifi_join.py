"""One explicit Wi-Fi association via the current private RAM monitor.

This client has no USB commands. The owning monitor checks the trial mode
and serializes the transfer with log reads and orderly shutdown.
"""
import argparse,getpass,os,re,socket,stat,subprocess,sys
from pathlib import Path
from snapshot import PRIVATE,ROOT,check
from pack_ram import P,S,unpack_xnup
from ios_images import digest

TOOL=P/'out/probes/p1-join-usb'
def build():
    source=ROOT/'p1/src/join-usb.c'
    hdr=source.with_name('p1-join.h')
    check(hdr.read_bytes()==(S/'xnuloader/p1-join.h').read_bytes()==(S/'kernel/bsd/dev/p1-join.h').read_bytes(),
          'mismatched connection ABI')
    check(b'oem p1join ' in (S/'build/artifacts/loader.efi').read_bytes() and
          b'P1join: requested rc=' in (S/'build/artifacts/kernel.macho').read_bytes(),'missing RAM connection bridge')
    TOOL.parent.mkdir(exist_ok=True)
    subprocess.run(['clang','-std=c11','-Wall','-Wextra','-Werror','-O2','-I/opt/homebrew/include/libusb-1.0',
        source,'-L/opt/homebrew/lib','-lusb-1.0','-o',TOOL],check=True)
    return digest(TOOL)

def valid(b):
    if not 13<=len(b)<=99 or not re.fullmatch(rb'[0-9a-f]{4}[ -~]+',b):return False
    n,m=int(b[:2],16),int(b[2:4],16)
    return 1<=n<=32 and 8<=m<=63 and n+m+4==len(b)

def packet(name,secret):
    check(name.isascii() and secret.isascii(),'printable ASCII required')
    b=('%02x%02x'%(len(name),len(secret))+name+secret).encode()
    check(valid(b),'invalid network parameters')
    return b

def address(dest):
    check(dest.parent==PRIVATE/'runs' and dest.resolve()==dest and re.fullmatch(r'\d{8}T\d{6}Z',dest.name)
          and PRIVATE.resolve()==PRIVATE and not PRIVATE.stat().st_mode&0o077 and
          PRIVATE.stat().st_uid==os.getuid(),'wrong private run')
    return PRIVATE/('wifi-'+dest.name+'.sock')

def target(dest):
    return (all((dest/f).is_file() and not (dest/f).is_symlink() for f in
            ['ram-join','audio-probe','from-store.json','interactive','ios.xnup']) and
            not any((dest/f).exists() for f in ('request-stop','installed-package','use-var','lab.map','results.json',
                'candidate.json','interactive-returned')))

def verify(dest):
    check(target(dest),'active Wi-Fi test required')
    payload=unpack_xnup((dest/'ios.xnup').read_bytes())
    args=payload['cmdline'].rstrip(b'\0').split()
    check(set(payload)=={'cmdline','kernel','p1map','ramdisk'} and
          all(args.count(x)==1 for x in (b'p1_join=1',b'wifi_file=0',b'ufs_write=0',b'wifi=1',b'p1_rmtfs=1')) and
          len({x.split(b'=')[0] for x in args})==len(args) and
          not any(x.startswith((b'p1_bus=',b'var_hfs=',b'ufs_native=',b'loader_return_after=')) for x in args)
          and b'P1join: requested rc=' in payload['kernel'],'wrong association profile')
    check(TOOL.resolve()==TOOL and digest(TOOL)==(dest/'ram-join').read_text().strip(),'wrong USB helper')

class Monitor:
    def __init__(self,dest):
        verify(dest)
        self.dest=dest
        self.path=address(dest)
        if self.path.is_socket():
            check(self.path.lstat().st_uid==os.getuid() and not self.path.is_symlink(),'wrong socket owner')
            self.path.unlink()
        self.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        self.sock.bind(str(self.path))
        self.path.chmod(0o600)
        self.sock.listen(1)
        self.sock.setblocking(False)
    def close(self):
        self.sock.close()
        self.path.unlink(missing_ok=True)
    def poll(self):
        try:client,_=self.sock.accept()
        except BlockingIOError:return None
        with client:
            client.settimeout(1)
            try:
                data=b''
                while len(data)<100:
                    part=client.recv(100-len(data))
                    if not part:break
                    data+=part
                check(valid(data),'malformed association request')
                verify(self.dest)
                # Never echo subprocess arguments, input, stderr or device replies.
                rc=subprocess.run([TOOL],input=data,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=22).returncode
                rc=rc if 0<=rc<=5 else 6
            except (OSError,RuntimeError,subprocess.TimeoutExpired):rc=6
            try:client.sendall(bytes([rc]))
            except OSError:pass
            return rc

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('run')
    dest=PRIVATE/'runs'/ap.parse_args().run
    path=address(dest)
    check(target(dest) and path.is_socket() and not path.is_symlink() and path.stat().st_uid==os.getuid() and
          not path.stat().st_mode&0o077,'no matching active RAM monitor')
    check(sys.stdin.isatty(),'use an interactive terminal')
    data=packet(getpass.getpass('Network: '),getpass.getpass('Passphrase: '))
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
        client.settimeout(35)
        client.connect(str(path))
        client.sendall(data)
        client.shutdown(socket.SHUT_WR)
        result=client.recv(1)
    check(result==bytes(1),'association not acknowledged, result '+str(result[0] if result else -1))
    print('Request delivered. Verify association, address and traffic separately.')
if __name__=='__main__':main()
