"""Android board inputs only. No phone numbers, network or equipment identifiers."""
import json,re
from pathlib import Path
from snapshot import adbtext,check,identity,PRIVATE,ROOT
from board import P
def main():
    check(identity()==(PRIVATE/'pre-p1/.target').read_text(),'target')
    manifest=json.loads((P/'private/vendor/manifest.json').read_text())
    facts={}
    for k in ['ro.boot.hwc','ro.boot.hwversion']:
        v=adbtext('getprop '+k)
        check(re.fullmatch('[A-Za-z0-9.]{1,12}',v),'unexpected board attribute')
        facts[k]=v
    for k in ['rearMain','frontMain','rearTele','rearUltra']:
        v=adbtext('getprop persist.vendor.camera.'+k+'.info')
        check(re.fullmatch('/vendor/lib64/camera/com[.]qti[.]sensormodule[.]raphael_[a-z0-9_]+[.]bin',v) and
              manifest['camera/'+Path(v).name]['source']==v,'module '+k)
        facts[k]=Path(v).name
    facts['backlight_max']=int(adbtext('cat /sys/class/backlight/panel0-backlight/max_brightness'))
    states=adbtext('getprop gsm.sim.state').split(',')
    facts['sim_loaded']=[i+1 for i,state in enumerate(states) if state=='LOADED']
    check(identity()==(PRIVATE/'pre-p1/.target').read_text(),'target changed')
    (ROOT/'evidence/p1/board-facts.json').write_text(json.dumps(facts,indent=2)+'\n')
    print(facts)
if __name__=='__main__': main()
