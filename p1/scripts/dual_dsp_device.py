"""Check independent audio and sensor lifetimes in one physical RAM boot."""
import re,hashlib
from snapshot import check
from sensor_rpc_device import fields

def events(text):
    records=[s for s in text.splitlines() if 'P1pair:' in s]
    formats=('attached audio_slot audio_cb','memory audio_bytes sensor_bytes',
             'mapped sensor_slot sensor_cb audio_live','restored audio_live')
    check(len(records)==len(formats) and text.count('P1pair:')==len(records),'dual edge records')
    a,m,s,r=[fields(line,'P1pair',fmt) for line,fmt in zip(records,formats,strict=True)]
    check(a['attached']==m['memory']==s['mapped']==s['audio_live']==r['restored']==r['audio_live']==1,
          'missing mapping or audio route lost')
    check(m['audio_bytes']==m['sensor_bytes']==196608,'unverified SMEM sizes')
    for k in ('slot','cb'):
        x,y=a['audio_'+k],s['sensor_'+k]
        check(x<256 and y<256 and x!=y,'colliding SMMU '+k)
    return a,m,s,r

def one(text,pattern):
    rows=list(re.finditer('^'+pattern+'$',text,re.M))
    check(len(rows)==1,'missing or duplicate event '+pattern[:32])
    return rows[0]

def verify(text,final,link,*,passive=False):
    if 'service' in link:
        check(text.count('P1pair: joined=')==1 and 'P1pair: joined=1 active=0 link=0 held=0' in text,
              'service join lost')
        a,m,s,r=events(text.split('P1pair: joined=')[0])
    else:a,m,s,r=events(text)
    dma=link['rpc']['translation']
    check(link['rpc']['clean'] and link['ssc']['clean'] and
          (dma['index'],dma['context'])==(s['sensor_slot'],s['sensor_cb']),'unverified sensor DMA route')
    check('sound: THE AUDIO STREAM GOES THROUGH CONTEXT %d of the SMMU,'%a['audio_cb'] in text
          and 'match register %d sends stream 0x1b21 through it'%a['audio_slot'] in text and
          'sound: raphael iOS media sink connected, software attenuation 240 eighths dB;' in text,
          'unverified playback mapping')
    if passive:
        import passive_loc,store_motion_report
        passive_loc.observed(text)
        check(link.get('passive') and 'service' in link and link['clean_link'] and
              all(link['shutdown'].values()) and not link['motion']['control_probe_started'] and
              not link['compass']['request'] and not link['compass']['known_fault_records'] and
              link['compass']['backboardd_spawns']==link['motion']['locationd_spawns']==1,
              'unverified passive device service')
        return dict(audio=a,sensor=s,memory=m,released=r,
            feeder=store_motion_report.feeder(final.encode()),playback_tested=False)
    start=one(text,r'K20/P1 playback category=1 active=1 speaker=1 volume_milli=(\d+) err=0')
    player=one(text,r'K20/P1 playback prepared=1 started=1 duration_ms=1200 progressed_ms=(\d+) advances=(\d+) err=0')
    close=one(text,r'K20/P1 playback closed=1 rc=0')
    check(text.count('K20/P1 playback ')==3 and 0<int(start[1])<=1000 and
          1000<=int(player[1])<=1200 and 3<=int(player[2])<=45,'fixture progression')
    seq=[text.index(x) for x in ('adsp: THE AUDIO DSP IS UP AND LINKED','P1pair: attached=',
        'P1pair: memory=','P1pair: mapped=','P1motion: tick=0 ')]
    seq.extend([start.start(),player.start(),close.start()])
    seq.extend(text.index(x) for x in ('P1sensor: pas=518 ','P1pair: restored=','P1sdma: stage=','P1sensor: done=10 clean=1'))
    check(all(x<y for x,y in zip(seq,seq[1:])),'unexpected audio and sensor lifetimes')
    before=text[:start.start()];after=text[close.end():]
    amp=text[start.end():player.start()]
    status=one(amp,r'tfa9874: AMPE requested, status=(0x[0-9a-f]+) state=.*')
    check(int(status[1],16)&0x6080==0x6080 and 'sound: raphael media amplifier started' in amp and
          'tfa9874: amplifier powered down and reset, GPIO restored' in after,'unexpected amplifier cycle')
    def counts(part,pattern):
        return [tuple(map(int,x)) for x in re.findall(pattern,part,re.M)]
    tick=r'^P1motion: tick=(\d+) accel=(\d+) gyro=(\d+) mag=(\d+) '
    stream=r'^sound: raphael media ios=(\d+) fed=(\d+) peak=(\d+) back=(\d+) errors=(\d+) underflows=(\d+) on=(\d+) fault=(\d+)$'
    steps=counts(before,tick);next_steps=counts(after,tick)
    media=counts(before,stream);next_media=counts(after,stream)
    check(steps and next_steps and media and next_media and
          all(y>x>0 for x,y in zip(steps[-1],next_steps[0],strict=True)) and
          all(next_media[0][i]>media[-1][i] for i in (0,1,3)) and
          all(not (x[4] or x[5] or x[7]) for x in counts(text,stream)),'missing progress across fixture or media error')
    final,sep,kmsg=final.partition('\n--- kernel message buffer ---\n')
    check(sep and '== END OF LOG ==' in kmsg,'missing terminal message buffer')
    joined=one(final,r'P1pair: joined=1 active=0 link=0 held=0')
    check(final.count('P1pair: joined=')==1,'repeated sensor join')
    feeder=one(final,r'sound: the feeder stops: (\d+) periods written \((\d+) could not be sent\), (\d+) given back \((\d+) with an error\), (\d+) underflows; from iOS (\d+) frames came, (\d+) went to the DSP, (\d+) of silence filled in')
    vals=tuple(map(int,feeder.groups()))
    check(vals[0]>=next_media[0][3] and not (vals[1] or vals[3] or vals[4]) and
          vals[5]==vals[6]>=next_media[0][1] and 0<=vals[0]-vals[2]<=8 and vals[6]+vals[7]==960*vals[0],'invalid feeder release')
    stopped=one(final,r'adsp: the audio DSP is off:.*and TrustZone has shut it down.*')
    off=one(final,r"sound: everything of the sound's is stopped and put back.*")
    for event in (joined,feeder,off,stopped):
        one(kmsg,r'\[ *\d+\.\d+\]: '+re.escape(event.group()))
    check(joined.start()<feeder.start()<off.start()<stopped.start(),'audio teardown order')
    return dict(audio=a,smem=m,sdsp=s,release=r,
        playback=dict(duration_ms=1200,progressed_ms=int(player[1]),advances=int(player[2]),
            output_volume_milli=int(start[1]),speaker=True,amp_readback=int(status[1],16),
            powered_down=True,audibility_verified=False),
        overlap=dict(sensor_checkpoints=[steps[-1],next_steps[0]],checkpoint_fields=['tick','accel','gyro','mag'],
            checkpoint_within_playback=bool(counts(amp,tick)),ios_frames_added=next_media[0][0]-media[-1][0],
            dsp_frames_added=next_media[0][1]-media[-1][1]),
        feeder=dict(zip('submitted failed returned errors underflows ios_frames fed_frames silence_filled'.split(),vals,strict=True)),
        sensor_joined=True,audio_stopped=True,audio_alive_after_sensor_release=True,
        in_flight_at_feeder_stop=vals[0]-vals[2],same_boot=True,terminal_console_sha256=hashlib.sha256(final.encode()).hexdigest())

def _kernel_status(line,formats):
    """SSC ticks are uint64_t. Ranges are signed triples, not scalar fields."""
    tag=line.partition(':')[0]
    if line.startswith('P1ssc: stream='):
        keys='stream configs samples changes first last disable reply result error'.split()
        m=re.fullmatch('P1ssc: '+' '.join(k+r'=(\d+)' for k in keys),line)
        check(m and all(int(x)<1<<(64 if k in ('first','last') else 32)
                        for k,x in zip(keys,m.groups(),strict=True)),'invalid SSC stream counters')
    elif line.startswith('P1ssc: range='):
        m=re.fullmatch(r'P1ssc: range=(\d+) min=(-?\d+)/(-?\d+)/(-?\d+) max=(-?\d+)/(-?\d+)/(-?\d+)',line)
        check(m and 0<int(m[1])<2**32 and all(-2**31<int(x)<2**31 for x in m.groups()[1:]),'invalid SSC range')
    else:
        fields(line,tag,formats[tag])

def _reverse_status(line,tail,kmsg,kernel,users):
    """A kernel prefix can resume either before or after the HID newline."""
    offset=line.index('P1hid: ')
    prefix=line[:offset];body=line[offset:]
    tag=prefix.partition(':')[0]
    pattern='P1hid: (?:'+' '.join(k+(r'=-?\d+' if k=='us' else r'=\d+')
              for k in users['P1hid'].split())+r'|done=\d+ failures=\d+ mask=\d+)'
    matches=[]
    for m in re.finditer(r'^\[ *\d+\.\d+\]: ('+re.escape(prefix)+r'[^\n]*)$',kmsg,re.M):
        msg=m[1];suffix=msg[len(prefix):]
        if not suffix:continue
        if tail==suffix and re.fullmatch(pattern,body):
            matches.append((msg,body,len(body),True))
        if body.endswith(suffix):
            user=body[:-len(suffix)]+tail
            if re.fullmatch(pattern,user):
                matches.append((msg,user,len(body)-len(suffix),False))
    check(len(matches)==1,'ambiguous or absent independent kernel status')
    msg,user,at,first=matches[0]
    _kernel_status(msg,kernel)
    test=prefix+user[:at]+('\n' if first else '')+msg[offset:]+('' if first else '\n')+user[at:]
    check(test==line+'\n'+tail,'reverse status round trip')
    return ([user,msg] if first else [msg,user]),dict(outer=tag,inner='P1hid',offset=offset,
        user_split=at,independent_kernel=True,user_ended_first=first)

def _launchd_status(line,tail,final,kernel):
    """Match a launchd stub message interspersed with one SSC record.
    Only the independently timestamped kernel message supplies sensor bytes.
    Every other byte must match the full launchd grammar in original order.
    """
    console,mark,kmsg=final.partition('\n--- kernel message buffer ---\n')
    raw=line+'\n'+tail+'\n'
    check(mark and len(raw)<1024 and console.count('\n'+raw)==1,'missing terminal launchd witness')
    prefix=r'com\.apple\.xpc\.launchd\|\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{6} '
    if 'P1ssc:' in line:
        tag='P1ssc';at=line.index('P1ssc:')
        header=re.match(prefix+r'\(pid/\d+ \[[A-Za-z0-9_.-]+\]\) ',line)
        end=re.fullmatch(r'(?:[a-z]+ )?for (com\.apple\.[\w.-]+)',tail)
        check(header and end and header.end()<=at,'partial launchd service stub')
        outer=header[0]+'<Notice>: Service stub created for '+end[1]
    else:
        # Require another intact launchd line with precisely the same
        # diagnostic body, as well as the independent timestamped kmsg.
        tag='P1decode';at=line.index('P1deco')
        header=re.match(prefix,line)
        check(header and header.end()<=at and tail,'partial launchd lookup')
        bodies=set(re.findall('^'+prefix+r'(\(user/501\) <Warning>: failed lookup: name = com\.apple\.[\w.-]+, '
            r'flags = 0x[0-9a-f]+, requestor = [\w.-]+\[\d+\], error = 3: No such process)$',console,re.M))
        choices=[header[0]+s for s in bodies if s.endswith(tail) and (header[0]+s).startswith(line[:at])]
        check(len(choices)==1,'no unique intact lookup witness')
        outer=choices[0]
    check(outer.startswith(line[:at]) and outer.endswith(tail),'unmatched launchd fragments')
    # At each byte, the cursor in the independent SSC message and the
    # launchd cursor must sum to the number of consumed bytes.
    src=line[at:];stub=outer[at:len(outer)-len(tail)]
    matches=[]
    for msg in re.findall(r'^\[ *\d+\.\d+\]: ('+tag+r': [^\n]+)$',kmsg,re.M):
        if len(msg)+len(stub)!=len(src):continue
        states={0}
        for pos,c in enumerate(src):
            nxt=set()
            for j in states:
                if msg[j:j+1]==c:nxt.add(j+1)
                if stub[pos-j:pos-j+1]==c:nxt.add(j)
            states=nxt
            if not states:break
        if len(msg) in states:matches.append(msg)
    check(len(matches)==1,'absent or ambiguous launchd/SSC record')
    _kernel_status(matches[0],kernel)
    return [matches[0],outer],dict(outer='launchd',inner=tag,offset=at,
        interspersed=len(stub),independent_kernel=True,sha256=hashlib.sha256(raw.encode()).hexdigest())

def separate(text,final):
    """A character-at-a-time HID status may surround one whole kernel line.

    Require byte-identical evidence in the final read and both complete
    grammars. Do not fill digits, drop payloads, or edit the raw log.
    """
    users={
        'P1hid': 'tick type service opened us sets copies seen sent nonzero corrected over stale errors',
        'P1field': 'pairs raw_min raw_max adjusted_min adjusted_max gyro_prior mag_prior gyro_missed mag_missed'}
    kernel={
        'P1ssc': 'slot type sent reply client result error packets bad foreign late other close',
        'P1suid': 'type reports named last_named count',
        'P1cal': 'type events quality flags applied',
        'P1initial': 'type before after',
        'P1rot': 'type unreliable low medium high published',
        'P1quality': 'type unavailable low medium high missing factory published batched',
        'P1decode': 'type envelope format stamp payload min max rate dri present trusted'}
    # At service shutdown a HID summary can be interrupted more than once.
    # Require a full, ordered kernel-buffer witness for every inserted line,
    # and the exact interleaved bytes in the terminal console. Never repair
    # a missing value or infer the order from sensor counts.
    lines=text.split('\n');out=[];proof=[];i=0
    while i<len(lines):
        line=lines[i];i+=1
        name=line.partition(':')[0]
        if line.startswith('com.apple.xpc.launchd|') and ('P1ssc:' in line or 'P1deco' in line):
            check(i<len(lines)-1,'partial launchd/SSC record')
            parts,detail=_launchd_status(line,lines[i],final,kernel)
            out.extend(parts);proof.append(detail);i+=1;continue
        if line.startswith('MESA: error: ') and 'P1sdma: stage=' in line:
            console,mark,kmsg=final.partition('\n--- kernel message buffer ---\n')
            check(mark and i<len(lines)-1,'partial Mesa submit dump')
            at=line.index('P1sdma: stage=')
            inner=line[at:];outer=line[:at]+lines[i];raw=line+'\n'+lines[i]+'\n'
            fields(inner,'P1sdma','stage on index context sid bytes conflict changed restore retained')
            one(kmsg,r'\[ *\d+\.\d+\]: '+re.escape(inner))
            check(console.count('\n'+raw)==1 and re.fullmatch(
                r'MESA: error: msm_dump_submit:\d+: +cmd\[\d+\]: type=\d+, submit_idx=\d+, submit_offset=\d+, size=\d+',outer)
                and outer[:at]+inner+'\n'+outer[at:]+'\n'==raw,'unconfirmed interleaved DMA status')
            proof.append(dict(outer='MESA',inner='P1sdma',offset=at,independent_kernel=True,
                sha256=hashlib.sha256(raw.encode()).hexdigest()))
            out.extend([inner,outer]);i+=1;continue
        if name in kernel and 'P1hid: ' in line:
            console,mark,kmsg=final.partition('\n--- kernel message buffer ---\n')
            check(mark and i<len(lines)-1 and lines[i],'partial reverse console status')
            raw=line+'\n'+lines[i]+'\n'
            check(console.count('\n'+raw)==1,'missing terminal console witness')
            parts,detail=_reverse_status(line,lines[i],kmsg,kernel,users)
            proof.append(dict(**detail,sha256=hashlib.sha256(raw.encode()).hexdigest()))
            out.extend(parts);i+=1;continue
        if name=='P1hid' and ('P1decode: ' in line or 'P1initial: ' in line):
            _,mark,kmsg=final.partition('\n--- kernel message buffer ---\n')
            check(mark,'missing concurrent kernel records')
            pattern='P1hid: '+' '.join(k+(r'=-?\d+' if k=='us' else r'=\d+') for k in users[name].split())
            pieces=[];messages=[];at=i-1;last=-1
            for _ in range(24):
                check(at<len(lines)-1 and lines[at],'partial multi-line status')
                frag=lines[at];at+=1
                m=re.search(r'P1(?:initial|decode|ssc|cal|suid|rot|quality): ',frag)
                if not m:
                    pieces.append(frag);break
                pieces.append(frag[:m.start()]);inner=frag[m.start():];tag=inner.partition(':')[0]
                _kernel_status(inner,kernel)
                pos=one(kmsg,r'\[ *\d+\.\d+\]: '+re.escape(inner)).start()
                check(pos>last,'kernel order differs from console')
                messages.append(inner);last=pos
            else:check(False,'unterminated HID summary')
            outer=''.join(pieces);raw='\n'.join(lines[i-1:at])+'\n'
            check(re.fullmatch(pattern,outer) and final.count('\n'+raw)==1 and messages and
                  ''.join(a+b+'\n' for a,b in zip(pieces[:-1],messages,strict=True))+pieces[-1]+'\n'==raw,
                  'unconfirmed HID fragments')
            proof.append(dict(outer=name,inner=[m.partition(':')[0] for m in messages],
                spans=list(map(len,pieces)),sha256=hashlib.sha256(raw.encode()).hexdigest()))
            out.extend(messages+[outer]);i=at;continue
        other=re.search(r'P1(?:ssc|suid|cal|rot|quality): ',line)
        if name not in users or not other:
            out.append(line);continue
        check(i<len(lines)-1 and bool(lines[i]) and other.start()>len(name)+2,'partial console record')
        prefix,inner,tail=line[:other.start()],line[other.start():],lines[i]
        outer=prefix+tail;tag=inner.partition(':')[0]
        _kernel_status(inner,kernel)
        if tag in ('P1rot','P1quality') or inner.startswith(('P1ssc: stream=','P1ssc: range=')):
            _,mark,kmsg=final.partition('\n--- kernel message buffer ---\n')
            check(mark,'missing independent rotation record')
            one(kmsg,r'\[ *\d+\.\d+\]: '+re.escape(inner))
        pattern=name+': '+' '.join(k+(r'=-?\d+' if k=='us' else r'=\d+') for k in users[name].split())
        raw=line+'\n'+tail+'\n'
        check(re.fullmatch(pattern,outer) and final.count('\n'+raw)==1,'unconfirmed interrupted status')
        check(outer[:len(prefix)]+inner+'\n'+outer[len(prefix):]+'\n'==raw,'status round trip')
        proof.append(dict(outer=name,inner=tag,offset=len(prefix),sha256=hashlib.sha256(raw.encode()).hexdigest()))
        out.extend([inner,outer]);i+=1
    return '\n'.join(out),proof

GAP=b'\n\n[... the log between the first 256 KB and the last 1 MB was dropped ...]\n\n'
def finish(live,terminal,*,static_head=None):
    """Include shutdown once, proving the entire overlap with the last live read."""
    from camera_cycles import HEAD,RING
    _,mark,chunk=terminal.partition(b'== KERNEL LOG ==\n')
    ring,sep,kmsg=chunk.partition(b'\n--- kernel message buffer ---\n')
    head=live[:HEAD] if static_head is None else static_head
    check(mark and sep and kmsg.endswith(b'== END OF LOG ==\n') and len(head)==HEAD and
          len(ring)==HEAD+RING and ring[:HEAD]==head and ring[HEAD:].startswith(GAP),
          'unknown terminal ring or inconsistent static head')
    tail=ring[HEAD+len(GAP):]
    anchor=live[-4096:]
    n=tail.find(anchor)+len(anchor)
    check(len(anchor)==4096 and tail.count(anchor)==1 and 65536<=n<=len(live) and
          tail[:n]==live[-n:] and n<len(tail),'non-unique or incomplete terminal overlap')
    return live+tail[n:],dict(live_bytes=len(live),terminal_overlap=n,terminal_new_bytes=len(tail)-n)

def retained_windows(files,terminal):
    """Allow exactly one retention gap. Never infer records in the gap."""
    from camera_cycles import sequences,HEAD,RING,LIVE
    stamps=[int(f.stem[5:]) for f in files if f.name!='before-stop.log']
    gaps=[i+1 for i,(x,y) in enumerate(zip(stamps,stamps[1:])) if y-x>120]
    check(len(gaps)==1 and all(x<y for x,y in zip(stamps,stamps[1:])), 'unexpected live retention pattern')
    at=gaps[0]
    check(1<at<len(stamps)-1 and stamps[at-1]<=240 and len(stamps)-at==32,'unexpected retention windows')
    groups=[files[:at],files[at:]]
    chunks=list(sequences(files))
    check(len(chunks)==2 and all(list(sequences(g))==[part] for g,part in zip(groups,chunks,strict=True)),
          'additional gap inside retained window')
    a,b=chunks
    check(len(a)>=HEAD+RING and len(b)>=RING and b'P1service: streaming=1 finite=0' in a and
          b'P1service:' not in b and b'P1pair: mapped=' in a,'missing startup or duplicate service')
    for f in files:
        _,mark,x=f.read_bytes().partition(LIVE)
        check(mark and (x or f==files[0]) and len(x)<=HEAD+RING and x[:HEAD]==a[:min(HEAD,len(x))],'different boot in live readings')
    last,proof=finish(b,terminal,static_head=a[:HEAD])
    # Only whole lines are eligible. Keep an explicit non-event delimiter.
    first=a[:a.rfind(b'\n')+1]
    last_body=last[last.index(b'\n')+1:]
    points=[list(map(int,re.findall(rb'^P1motion: tick=(\d+) ',x,re.M))) for x in (first,last_body)]
    check(all(len(x)>=2 for x in points) and points[0][0]==0 and points[0][-1]+200<points[1][0] and
          points[0][-1]%200==points[1][0]%200==0,'unverified service window endpoints')
    windows=[dict(files=len(g),bytes=len(x),sha256=hashlib.sha256(x).hexdigest(),
                 first_motion_tick=t[0],last_motion_tick=t[-1]) for g,x,t in zip(groups,chunks,points,strict=True)]
    proof.update(files=len(files),windows=windows,entire_live_history=False,
        first_read_empty=not bool(files[0].read_bytes().partition(LIVE)[2]),
        gap_between_snapshot_seconds=[stamps[at-1],stamps[at]],static_head_verified=True,
        final_window_with_shutdown_sha256=hashlib.sha256(last).hexdigest(),
        unobserved_motion_ticks=[points[0][-1]+200,points[1][0]-200],
        missing_motion_checkpoints=(points[1][0]-points[0][-1])//200-1,
        limitation='Only retained windows and terminal counters were checked. No continuity or fault-free claim inside the gap.')
    proof['last_window_live_bytes']=proof.pop('live_bytes')
    return first+b'\n[unobserved interval]\n'+last_body,proof

def lifetime(text):
    on=one(text,r'P1service: streaming=1 finite=0')
    off=one(text,r'P1service: ticks=(\d+) streams=(\d+) answered=(\d+) drained=([01]) us=(\d+)')
    ticks,streams,answered,drained,elapsed=map(int,off.groups())
    check(text.count('P1service:')==2 and on.start()<off.start() and
          104<=ticks<=10000000 and streams==answered==10 and drained and elapsed<=2000000,
          'incomplete orderly service drain')
    check(text.index('P1pair: mapped=')<on.start()<text.index('P1motion: tick=0 ')<off.start()<
          text.index('P1ssc: slot=')<text.index('P1pair: restored=')<text.index('P1pair: joined='),
          'service lifetime order')
    return dict(ticks=ticks,active_streams=streams,disable_replies=answered,drain_us=elapsed,
                host_shutdown=True,passed_finite_kernel_window=ticks>1800)
