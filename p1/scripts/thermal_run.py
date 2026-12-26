"""Retry only the read-only Android temperature preflight. Never schedules a
phone reboot, kernel timeout, or unattended installation."""
import argparse,os,re,subprocess,sys,time
from pathlib import Path
from snapshot import check,identity,adbtext
from ram import PRE,log
def wait_for_cooling(limit=405,max_wait=1200):
    check(200<=limit<=415,'invalid launch temperature')
    start=time.monotonic()
    last=None
    while True:
        check(identity()==(PRE/'.target').read_text(),'different phone')
        s=adbtext('dumpsys battery')
        t=int(re.search('temperature: (-?[0-9]+)',s)[1])
        charge=int(re.search('level: ([0-9]+)',s)[1])
        check(50<=t and 40<=charge<=100,'temperature or battery reading invalid')
        if last is None or abs(t-last)>=5 or t<=limit:
            log('Android battery',charge,'percent at',t/10,'C');last=t
        if t<=limit:return
        check(time.monotonic()-start<max_wait,'battery still warm, inspect load')
        time.sleep(12)
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--limit',type=int,default=405)
    a=ap.parse_args()
    wait_for_cooling(a.limit)
