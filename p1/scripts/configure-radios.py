#!/usr/bin/env python3
"""Prepare exact launchd service definitions for the iOS RAM volume."""
from pathlib import Path
import plistlib,sys,os,subprocess
from snapshot import check
def setup(tree,bt=False,wifi=False):
    d=tree/'LaunchDaemons'; src=tree.parent.parent/'sysimage/rootfs/System/Library/LaunchDaemons'
    check(d.is_dir() and not d.is_symlink() and src.is_dir(),'missing jobs')
    def one(label,program,env=None):
        name=label+'.plist'
        if label=='com.hakios.wifi':job=plistlib.loads((tree.parent/name).read_bytes())
        else:job=plistlib.loads((src/name).read_bytes())
        check(job.get('Label')==label,'unexpected job '+label)
        if 'Program' in job:
            check(label=='com.apple.wifid' and job['Program']==program and 'ProgramArguments' not in job,'program '+label)
        elif label=='com.apple.BlueTool':
            check(job['ProgramArguments'][0]=='/usr/sbin/BlueTool','different BlueTool')
            job['ProgramArguments']=[program]
        else:check(job['ProgramArguments'][0]==program,'program '+label)
        path=tree/program[len('/redwood/'):] if program.startswith('/redwood/') else tree.parent/'sysroot'/program[1:]
        check(path.is_file(),'missing '+program)
        if program.startswith('/redwood/'):path.chmod(0o755)
        job.pop('_LimitLoadToDeviceTree',None)
        job['StandardErrorPath']='/dev/console'
        if env:job.setdefault('EnvironmentVariables',{}).update(env)
        dest=d/name
        check(not dest.is_symlink(),'unexpected link')
        dest.write_bytes(plistlib.dumps(job,fmt=plistlib.FMT_BINARY))
        dest.chmod(0o644)
        print(label,program)
    if bt:
        one('com.apple.BlueTool','/redwood/bin/BlueTool_raphael')
        one('com.apple.bluetoothd','/usr/sbin/bluetoothd',{'BT_HCI_TRANSPORT':'H4:POSIX:com.raphael.bt.uart,115200','OS_ACTIVITY_DT_MODE':'YES'})
    if wifi:
        one('com.apple.wifid','/usr/sbin/wifid')
        one('com.hakios.wifi','/redwood/bin/net_test')
if __name__=='__main__':setup(Path(sys.argv[1]).resolve(),'--bt' in sys.argv,'--wifi' in sys.argv)
