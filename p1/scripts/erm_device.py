"""Phase-aligned, stationary ERM measurement. Preserve only aggregates.
The units are RMS of successive 3-axis differences, not waveform frequency
or the force perceived by a user. The primary endpoint is acceleration.
"""
import math,re,statistics
from snapshot import check
SCHEDULE=(0,1,1,0,1,0,0,1,0,1,1,0)
WINDOWS=((-400000,-30000),(0,159999),(270000,500000))
def evaluate(rows,text):
    check(len(rows)==109,'incomplete ERM trace')
    expected=dict(complete=12,pulses=6,fault=0)
    check(rows[-1]==expected and
          text.count('raphael-haptic: worker done events=6 capped=0 fault=0 PCM=0')==1 and
          text.count('raphael-haptic: ERM configured, standby readback passed')==1 and
          text.count('raphael-haptic: type=0x15 subtype=0x9 writable=1')==1 and
          'raphael-haptic: SPMI transfer failed' not in text and
          'raphael-haptic: iOS pulse' not in text,'missing independent haptic status')
    trials=[];last=0;serials=[0,0]
    for i,active in enumerate(SCHEDULE):
        begin=rows[9*i]
        check(list(begin)=='trial drive begin_us lag duration'.split() and begin['trial']==i and begin['drive']==active
            and begin['begin_us']>last+1200000 and 0<=begin['lag']<=5000 and 55000<=begin['duration']<=80000,
            'bad pulse timing or control scheduling')
        last=begin['begin_us']
        item=dict(begin)
        for j,key in enumerate(['accel','gyro']):
            k=i*9+1+j*4
            metric=rows[k]
            check(list(metric)=='index axis serial gap bad'.split() and (metric['index'],metric['axis'])==(i,j) and
                metric['serial']>serials[j]+32 and metric['serial']>=3000 and min(metric['bad'],metric['gap'])>=0,
                'reused IMU window')
            serials[j]=metric['serial']
            valid=not metric['bad'] and 0<metric['gap']<=60000
            windows=[]
            for phase,(a,b) in enumerate(WINDOWS):
                v=rows[k+1+phase]
                check(list(v)=='id sensor phase n sum peak at'.split() and (v['id'],v['sensor'],v['phase'])==(i,j,phase)
                      and 0<=v['n']<=64 and 0<=v['peak']<=v['sum']<=v['n']*v['peak'] and
                      ((not v['peak'] and not v['at']) or a<=v['at']<=b),'invalid IMU window')
                n=v['n']
                valid=valid and (13,5,8)[phase]<=n<=(24,12,17)[phase]
                windows.append(dict(n=n,sum=v['sum'],peak=v['peak'],peak_us=v['at'],
                    rms=round(math.sqrt(v['sum']/n),3) if n else None))
            item[key]=dict(serial=metric['serial'],gap=metric['gap'],bad=metric['bad'],valid=valid,windows=windows)
        trials.append(item)
    result={}
    for name in ('accel','gyro'):
        valid=[t for t in trials if t[name]['valid']]
        on=[t[name]['windows'] for t in valid if t['drive']]
        off=[t[name]['windows'] for t in valid if not t['drive']]
        r=dict(valid_on=len(on),valid_off=len(off),separated=False)
        if min(len(on),len(off))>=5:
            def summary(items):return [round(statistics.median(w[p]['rms'] for w in items),3) for p in range(3)]
            x=summary(on);y=summary(off);noise=max(1,x[0],x[2],*y)
            hits=sum(w[1]['rms']>=3*max(1,w[0]['rms'],w[2]['rms'],y[1]) for w in on)
            margin=min(w[1]['rms'] for w in on)-max(w[1]['rms'] for w in off)
            r.update(on_medians=x,off_medians=y,ratio=round(x[1]/noise,3),on_hits=hits,
                     margin=round(margin,3),separated=hits>=5 and x[1]>=3*noise and margin>0)
        result[name]=r
    return dict(complete=True,windows_us=WINDOWS,counts=expected,units={'accel':'mm/s^2','gyro':'mrad/s'},
        metric='RMS of successive 3-axis differences',summary=result,physical_response=result['accel']['separated'],
        human_feel_verified=False,ios_feedback_verified=False,trials=trials)

def live(text):
    from gnss_device import records
    return evaluate(records(text,'P1erm'),text)
