#!/usr/bin/env python3
"""Capture and validate the six UFS LUNs without opening phone block devices for writing."""
import csv,hashlib,json,struct,os,zlib
from pathlib import Path
from snapshot import ROOT,PRIVATE,identity,adb,adbtext,check
def validate(head,tail,g):
    bs,n=g['logical_block_bytes'],g['logical_blocks']
    first,last=g['first_usable_lba'],g['last_usable_lba']
    check(len(head)==bs*first and len(tail)==bs*(n-last-1),'short GPT capture')
    check(head[510:512]==b'\x55\xaa' and 0xee in head[450:511:16],'protective MBR')
    def parse(buf,index,offset):
        i=(index-offset)*bs
        h=buf[i:i+bs]
        magic,rev,size,crc,res,cur,other,left,right,guid,lba,cnt,stride,arrcrc=struct.unpack_from('<8sIIIIQQQQ16sQIII',h)
        check((magic,rev,res,cur,other,left,right)==(b'EFI PART',0x10000,0,index,n-index,first,last),'bad GPT geometry')
        check(92<=size<=bs and zlib.crc32(h[:16]+bytes(4)+h[20:size])==crc,'bad header CRC')
        check(stride==128 and cnt==g['gpt_slots'],'unexpected partition slots')
        start=(lba-offset)*bs;end=start+cnt*stride
        check(0<=start<end<=len(buf) and (end<=i or start>=i+bs),'array bounds')
        if index==1: check(lba==2,'unexpected primary array position')
        a=buf[start:end];check(zlib.crc32(a)==arrcrc,'bad partition CRC')
        return guid,a
    a=parse(head,1,0); b=parse(tail,n-1,last+1)
    check(a==b,'primary and secondary differ')
    rows=[];seen=set()
    for i,entry in enumerate(struct.iter_unpack('<16s16sQQQ72s',a[1]),1):
        kind,uid,x,y,flags,name=entry
        if kind==bytes(16): continue
        check(first<=x<=y<=last and uid!=bytes(16) and uid not in seen,'bad partition')
        seen.add(uid)
        check(all(y<u or x>v for _,_,u,v in rows),'overlap')
        rows.append((i,name.decode('utf-16le').split('\0')[0],x,y))
    check(len(rows)==g['entries'],'entry count mismatch')
    return rows
def capture():
    os.umask(0o077)
    path=PRIVATE/'pre-p1'
    check(identity()==(path/'.target').read_text(),'device changed')
    out=path/'gpt';out.mkdir(exist_ok=True,mode=0o700)
    table=json.loads((ROOT/'evidence/android-gpt-checks.json').read_text())
    with (ROOT/'evidence/android-gpt.tsv').open() as f: ref=list(csv.DictReader(f,delimiter='\t'))
    stats=[];manifest={}
    for i,g in enumerate(table):
        lun=g['lun'];check(lun=='sd'+chr(97+i),'unexpected LUN')
        bs,n=g['logical_block_bytes'],g['logical_blocks']
        check(bs==4096 and int(adbtext(f'cat /sys/class/block/{lun}/size'))*512==bs*n,'size changed')
        def read(off,count):
            cmd=f'dd if=/dev/block/{lun} bs={bs} skip={off} count={count} 2>/dev/null'
            a=adb(cmd)
            check(len(a)==bs*count and a==adb(cmd),'short or unstable GPT')
            return a
        head=read(0,g['first_usable_lba']);tail=read(g['last_usable_lba']+1,n-g['last_usable_lba']-1)
        entries=validate(head,tail,g)
        expected=[(int(x['index']),x['partition_name'],int(x['start_lba']),int(x['end_lba_inclusive'])) for x in ref if x['lun']==lun]
        check(entries==expected,lun+' differs from P0')
        for section,data in [('head',head),('tail',tail)]:
            p=out/(lun+'-'+section+'.bin')
            if not p.exists():
                with p.open('xb') as fd: fd.write(data);fd.flush();os.fsync(fd.fileno())
            check(p.read_bytes()==data,lun+' changed from backup')
            manifest[p.name]=hashlib.sha256(data).hexdigest()
        stats.append({'lun':lun,'entries':len(entries),'matches_p0':True,'both_crcs_ok':True})
        print(lun,len(entries),'entries verified',flush=True)
    check(len(stats)==6 and sum(x['entries'] for x in stats)==100,'incomplete UFS capture')
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    return stats
if __name__=='__main__': print(json.dumps(capture()))
