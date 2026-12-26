"""Restore omitted runtime source additions solely from the pinned V24 patches."""
import hashlib
from pathlib import Path
from snapshot import ROOT,check
from pack_ram import S,P
PATCH='0040-unixnu-runtime-on-development-555b13d5.patch'
SHA='92322ab6c126ed53601bfe4c0dc21354843ace764b44ffcb0bb2b0e95c118687'
NAMES={'crates/metal2vulkan-runtime/src/'+k:v for k,v in {
    'device/room.rs':'531abcf9e','shader_cache/system.rs':'c6e5cd185','stage_trace.rs':'3325dd04c'}.items()}
def originals(raw):
    check(hashlib.sha256(raw).hexdigest()==SHA,'V24 supplemental patch changed')
    found={}
    for block in raw.split(b'diff --git ')[1:]:
        rows=block.splitlines(keepends=True)
        if rows[1]!=b'new file mode 100644\n':continue
        name=rows[0].split()[0].decode()[2:]
        check(name in NAMES and name not in found and rows[:5]==[
            f'a/{name} b/{name}\n'.encode(),b'new file mode 100644\n',
            f'index 000000000..{NAMES[name]}\n'.encode(),b'--- /dev/null\n',f'+++ b/{name}\n'.encode()],
            'unexpected source addition')
        data=rows[6:]
        check(rows[5]==f'@@ -0,0 +1,{len(data)} @@\n'.encode() and all(s.startswith(b'+') for s in data),'bad source hunk')
        src=b''.join(s[1:] for s in data)
        check(hashlib.sha1(b'blob %d\0'%len(src)+src).hexdigest().startswith(NAMES[name]),'wrong Git blob')
        found[name]=src
    check(set(found)==set(NAMES),'missing additions')
    return found
def stage(files):
    dst=P/'src/metal/translator'
    for name,src in files.items():
        f=dst/name
        check(f.resolve()==f and f.parent.is_dir(),'unexpected translator path')
        if not f.exists():
            with f.open('xb') as out:out.write(src)
        check(f.read_bytes()==src,'existing source differs '+name)
        print(hashlib.sha256(src).hexdigest(),name)
if __name__=='__main__':
    src=S/'experiments/metal-apps-v24/userland/bridge/patches'/PATCH
    stage(originals(src.read_bytes()))

    for folder,file in [('canon','legacy_sampler.rs'),('bitcode','legacy_typed_tests.rs')]:
        stage({'crates/metal2vulkan-air/src/'+folder+'/'+file:(ROOT/'p1/src/metal'/file).read_bytes()})
