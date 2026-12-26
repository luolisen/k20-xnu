"""Corroborate the SDSP mailbox, DMA release and optional read-only registry."""
import re
from snapshot import check
from sensor_rpc_inputs import verify

MASK=0xc00001fe
def fields(line,tag,labels):
    names=labels.split()
    signed=('last','first_error','disk')
    m=re.fullmatch(tag+': '+' '.join(k+(r'=(-?\d+)' if k in signed else r'=(\d+)') for k in names),line)
    check(m,'invalid '+tag+' counters')
    row=dict(zip(names,map(int,m.groups()),strict=True))
    check(all((-2**31<=v<2**31 if k in signed else v<2**32) for k,v in row.items()),'counter overflow')
    return row

def file_summary(text,call,mail,req):
    grammar=[('P1sreg','ready disk size count hw format soc revision board version subtype'),
        ('P1sfile','requests ok malformed unsupported failed active stopped pending interfaces ctl'),
        ('P1sfile','files closed reads bytes dirs ends entries stats seeks seek_errors'),
        ('P1sfile','calibration config info control platform denied missing unknown'),
        ('P1sfile','first_error handle method in out bytes')]
    lines=[x for x in text.splitlines() if 'P1sreg:' in x or 'P1sfile:' in x]
    check(len(grammar)<=len(lines)<=len(grammar)+32,'missing file service records')
    reg,ops,io,paths,err=[fields(line,*spec) for line,spec in zip(lines[:5],grammar,strict=True)]
    check(text.index(lines[0])<text.index(lines[1])<text.index('P1frpc: open='),'file service order')
    methods={}
    for line in lines[5:]:
        entry=fields(line,'P1sfile','method count')
        m=entry['method']
        check(max(methods,default=-1)<m<32 and entry['count']>0,'bad method order or count')
        methods[m]=entry['count']
    check(reg['ready']<=1 and reg['hw']<=reg['ready'] and
          (not reg['ready'] or (reg['disk']==1 and reg['size']==168542 and reg['count']==204+6*reg['hw'])) and
          (not reg['hw'] or (6<=reg['format']<=65535 and reg['soc']==339 and reg['revision']==0x20002 and
           reg['board']==40)) and (not call['calls'] or reg['hw']),'unexpected registry or platform')
    n=ops['requests'];errors=ops['failed']+ops['malformed']+ops['unsupported']
    check(n<=8192 and n==ops['ok']+errors and ops['active']==req['request'] and
          ops['pending']<=ops['active'] and ops['stopped']<=ops['active'] and
          (not n or ops['active']) and (not ops['active'] or ops['stopped'] or ops['pending']) and
          ops['interfaces']+paths['unknown']<=ops['ctl'] and
          ops['ok']<=sum(methods.values())+ops['ctl']<=n,'file service accounting')
    check((call['calls']==5+n if ops['active'] else call['calls']<=5) and
          (not ops['pending'] or n and call['sent']==call['calls']) and
          (not (ops['active'] and not ops['stopped']) or
           (call['sent']-mail['replies']<=ops['pending'] and not call['failed'])),'file service transport mismatch')
    check(bool(err['first_error'])==bool(errors) and (errors or not any(err.values())) and
          err['first_error'] in (-5,0,1,2,14,20,38) and err['method']<=31 and err['bytes']<=256 and
          err['in']<=255 and err['out']<=255 and
          paths['denied']+paths['missing']+paths['unknown']+io['seek_errors']<=errors,'invalid file failure')
    for label,mid in (('files',19),('reads',4),('closed',3),('dirs',26),('ends',27),('entries',28),('stats',31),('seeks',9)):
        check(io[label]<=methods.get(mid,0),'unmatched method '+label)
    check(0<=io['files']-io['closed']<=64 and 0<=io['dirs']-io['ends']<=8 and
          io['seeks']+io['seek_errors']<=methods.get(9,0) and
          io['files']==sum(paths[k] for k in ('calibration','config','info','control','platform')) and
          io['bytes']<=61440*io['reads'] and (io['files'] or not (io['reads'] or io['seeks'])) and
          io['entries']<=158*io['dirs'] and (ops['interfaces'] or not methods),'inconsistent read-only file activity')
    return dict(index=reg,operations=ops,io=io,access=paths,first_error=err,methods=methods,
                files_closed=io['files']==io['closed'],directories_closed=io['dirs']==io['ends'],
                calibration_opened=bool(paths['calibration']),attributes_opened=bool(paths['platform']),
                read_data=bool(io['bytes']))

def parse(text,link,mode=4):
    expect=verify()['board']
    grammar=[('P1frpc','open intents steps calls sent failed wire last ms'),('P1frpc','replies bad foreign late notify isolated'),
             ('P1frpc','request handle method in out bytes'),('P1sdma','stage on index context sid bytes conflict changed restore retained'),
             ('P1sdma','fsr before after syndrome')]
    if mode>=5:grammar.append(('P1sdma','route quirk flush exact retired fault'))
    matches=[line for line in text.splitlines() if 'P1frpc:' in line or 'P1sdma:' in line]
    check(mode in (4,5,6,7,8,9,10,11) and len(matches)==len(grammar),'missing or duplicate FastRPC records')
    rows=[fields(line,*spec) for line,spec in zip(matches,grammar,strict=True)]
    call,mail,req,dma,fault=rows[:5]
    check(0<=call['steps']<=5 and call['steps']<=mail['replies']<=call['sent']<=call['calls'] and
          (call['steps']==5 and mode>=5 or call['calls']<=min(5,call['steps']+1)) and
          call['failed']<=1 and call['open']<=1 and call['calls']-call['sent']<=1 and call['sent']-mail['replies']<=1 and
          mail['isolated']<=1 and call['intents']<=expect['intents'] and
          (not call['open'] or call['intents']==expect['intents']) and (not call['sent'] or call['open']),
          'impossible SDSP transport or reply totals')
    check(req['request']==(call['steps']==5) and req['method']<=31 and req['in']<=255 and
          req['out']<=255 and req['bytes']<=256 and (req['request'] or not any(req.values())),'invalid SDSP request')
    check(dma['stage']<=18 and dma['on']==(dma['stage']==18) and dma['sid']==expect['sid'] and
          dma['bytes']==expect['bytes'] and dma['changed']<=14 and dma['conflict']<=1 and
          dma['restore']+dma['retained']==1 and not (dma['restore'] and dma['changed']) and
          (not call['calls'] or dma['on']),'invalid SDSP mapping')
    if call['open']:
        check('THE CHANNEL "fastrpcglink-apps-dsp" IS OPEN both ways' in text,'no GLINK opening')
    check(text.index('P1frpc: open=')<text.index('P1sensor: stage=')<text.index('P1sensor: pas=518')<
          text.index('P1sdma: stage=')<text.index('P1sensor: stop live='),'SDSP journal order')
    clean=bool(link['clean_link'] and dma['restore'] and not dma['conflict'] and not (fault['fsr']&MASK) and
               fault['before']==fault['after'] and not any(mail[k] for k in ('bad','foreign','late','notify','isolated'))
               and not (call['failed'] or call['wire']))
    result=dict(transport=call,mailbox=mail,request=req,translation=dma,faults=fault,clean=clean,
                attached=bool(call['steps']>=1),registered=bool(call['steps']>=3),
                listener_ready=bool(call['steps']>=4),reverse_request=bool(req['request']),files_served=False)
    if mode>=5:
        release=rows[5]
        check(max(release[k] for k in ('route','quirk','flush','exact','retired'))<=1 and
              release['exact']+release['retired']==dma['restore'] and release['fault']==(fault['fsr']&MASK) and
              (not (dma['on'] and dma['restore'] or release['retired']) or release['route'] and release['flush']) and
              (not release['quirk'] or release['route']),'unverified SDSP release')
        fs=file_summary(text,call,mail,req)
        result.update(release=release,registry=fs,files_served=bool(fs['read_data'] and call['sent']==call['calls']))
    return result
