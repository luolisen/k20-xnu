"""Raphael XNU command line. Account for the loader's fields and the trailing NUL."""
import re
from snapshot import check
CAPACITY=608

def planned(args,*,display=False):
    raw=args.encode('ascii')
    check(raw and not any(n<32 or n>=127 for n in raw),'invalid boot argument bytes')
    fields=set(args.split())
    names={x.split('=',1)[0] for x in fields}
    check(not names.intersection(('ufs_shared_pa','battery_shared_pa','display_shared_pa')),'reserved mailbox argument')
    prefix='debug=0x8 '
    if not names.intersection(('cpus','cpumask')):prefix+='cpus=1 '
    if 'rd' not in names:prefix+='rd=md0 '
    # The width is fixed even if the physical address starts with zeroes.
    if 'ufs=2' in fields:prefix+='ufs_shared_pa=0x'+'0'*16+' '
    if display:prefix+='display_shared_pa=0x'+'0'*16+' '
    if 'battery=1' in fields:prefix+='battery_shared_pa=0x'+'0'*16+' '
    return dict(capacity=CAPACITY,prefix=len(prefix),payload=len(raw),remaining=CAPACITY-1-len(prefix)-len(raw))

def require(args,*,display=False):
    doc=planned(args,display=display)
    check(doc['remaining']>=0,'Raphael loader would truncate the command line by %d bytes'%(-doc['remaining']))
    return doc

def observed(args,raw):
    """Match the complete command, not an arbitrary marker in a truncated prefix."""
    lines=re.findall(rb'(?m)^cmdline: ([^\r\n]+)',raw)
    check(len(lines)==1,'missing or repeated loader command')
    tail=args.encode('ascii');line=lines[0]
    check(line.endswith(tail),'kernel did not receive the exact payload arguments')
    prefix=line[:-len(tail)]
    doc=require(args,display=b'display_shared_pa=' in prefix)
    check(len(prefix)==doc['prefix'] and re.fullmatch(rb'debug=0x8 (?:cpus=1 )?(?:rd=md0 )?'
          rb'(?:ufs_shared_pa=0x[0-9a-f]{16} )?(?:display_shared_pa=0x[0-9a-f]{16} )?'
          rb'(?:battery_shared_pa=0x[0-9a-f]{16} )?',prefix),'unexpected loader prefix')
    return dict(**doc,command_bytes=len(line),complete=True)
