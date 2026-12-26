"""Verify raw GPU results and pipeline creation separately from desktop startup."""
import re,json,hashlib,os,sys
from snapshot import ROOT,PRIVATE,check
from pack_ram import P,unpack_xnup
from ios_images import digest
from store_recovery import write_json
from field_link import reads
from camera_cycles import sequences
import bootline,metal_probe,metal_recipes,metal_surface,metal_cross

def repeats(x):
    """Correlate fresh loader/device cycles. Never infer rendered frames per second."""
    if 'P1gpu:' not in x:return {}
    import gnss_device
    rows=gnss_device.records(x,'P1gpu')
    check(len(rows)>=2 and set(rows[-1])=={'completed','requested'} and rows[-1]['requested']==12,
          'missing repeat summary')
    passes=rows[:-1]
    for i,row in enumerate(passes,1):
        check(list(row)==['pass','ok','result','stage','steps','invalid','compute','render','import','us']
              and row['pass']==i and row['us']>0 and row['result']==row['stage'] and
              0<=row['compute']<=1000 and 0<=row['render']<=64 and 0<=row['import']<=4096 and
              row['steps']>=0 and row['invalid']>=0,'wrong repeat data')
        good=not any(row[k] for k in ('stage','invalid','compute','render','import')) and row['steps']==6
        check(row['ok']==int(good) and (good or i==len(passes)),'bad pass counted as completed')
    n=rows[-1]['completed']
    check(1<=len(passes)<=12 and n==sum(v['ok'] for v in passes) and (n==12 or not passes[-1]['ok']),
          'missing or repeated device cycles')
    return dict(repetitions=dict(requested=12,completed=n,all_correct=n==12,passes=passes,
        verified_samples=dict(compute=n*1000,render=n*64,host_pages=n*4096),
        scope='Fresh command queues and devices with shared cache. Host pages, no real Camera or Photos surface.'))

def parse(t):
    start='$ /redwood/bin/m2vtest /redwood/lib/libvulkan_freedreno.dylib /tmp/p1-m2v-cache /redwood/share/QuartzCore.metallib'
    end='$ /redwood/bin/hello_dyn P1-Metal-return'
    check(t.count(start)==t.count(end)==1 and t.index(start)<t.index(end),'incomplete probe lifetime')
    x=t.split(start,1)[1].split(end,1)[0]
    check(re.findall(r'^QuartzCore metallib: (\d+) bytes$',x,re.M)==['1014208'],'no 20F66 library')
    steps=[int(k,16) for k in re.findall(r'^\[ *\d+\.\d+ s\] step ([0-9a-f]+) ',x,re.M)]
    expected=[0x6501,0x6502,0x6503,0x6504,0x6505,0x6506,0x650f]
    check(steps and steps==expected[:len(steps)],'duplicate or skipped Metal step')
    result=re.findall(r'^result ([0-9a-f]+) stage ([0-9a-f]+): compute bad (\d+)/1000, render bad (\d+)/64, import bad (\d+)/4096$',x,re.M)
    qc=re.findall(r'^QuartzCore: (\d+) functions, kernels (\d+) ok (\d+) failed, vertex/fragment pairs (\d+) ok (\d+) failed \((\d+\.\d+) s\)$',x,re.M)
    check(len(result)==len(qc)==1,'missing probe results')
    code,stage=map(lambda s:int(s,16),result[0][:2])
    repeat=repeats(x)
    more=metal_recipes.census(x)
    bare=metal_recipes.baseline(x)
    if more:check(repeat and repeat['repetitions']['all_correct'] and bare,'missing baseline before recipe pass')
    blur=metal_recipes.blur(x,more.get('recipes'))
    surfaces=metal_surface.parse(x)
    if surfaces:check(blur and more,'missing bridge and shader observations')
    exit_code=more.get('recipes',{}).get('result',0)
    if not exit_code and blur and not blur['blur_readback']['all_passed']:exit_code=4
    if not exit_code and surfaces:exit_code=surfaces['surfaces']['terminal']['code']
    fail_repeat=repeat and not repeat['repetitions']['all_correct']
    # init.c prints a status only for a nonzero exit. The next foreground
    # job marker proves wait4 returned, even for an exit without a message.
    check(code==stage and ((code==0 and steps==expected) or (code!=0 and code in (steps[-1],0x65fe)))
          and not re.search(r'\[(?:killed by signal|could not run:)',x)
          and re.findall(r'^\[exit status (\d+)\]$',x,re.M)==(['1'] if code else ['2'] if fail_repeat else [str(exit_code)] if exit_code else []),'invalid probe exit')
    counts={}
    for i,(name,count,bad) in enumerate(zip(('compute','render','import'),(1000,64,4096),map(int,result[0][2:]),strict=True)):
        ran=len(steps)>=i+4
        check(0<=bad<=count and (ran or not bad),'invalid readback count')
        counts[name]=dict(executed=ran,samples=count if ran else 0,incorrect=bad if ran else None,
                          passed=ran and bad==0)
    n,ko,kf,po,pf=map(int,qc[0][:-1])
    check(ko+kf<=n and (len(steps)>=6 or not any((n,ko,kf,po,pf))),'invalid pipeline counts')
    return dict(**more,**bare,**repeat,**blur,**surfaces,dedicated_client='P1metal: dedicated=1 type=0' in x,steps=[hex(j) for j in steps],
        failure=hex(code) if code else None,readback=counts,all_readbacks_passed=all(d['passed'] for d in counts.values()),
        quartzcore=dict(functions=n,kernel_pass=ko,kernel_fail=kf,pair_pass=po,pair_fail=pf,completed=not code,
                        all_attempted_passed=not code and n>0 and ko>0 and po>0 and not(kf or pf)),
        seconds=float(qc[0][-1]),default_service_open_failed='IOServiceOpen(IOAcceleratorES, 0x4147) failed:' in x,
        validation_window_sha256=hashlib.sha256(x.encode()).hexdigest())

def report(n):
    e=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    check(e['manual_return_verified'] and e['installed_source']['data']=='ram' and e['returned_store']['installed_slot_verified']
          and not e['kernel_panic_in_received_log'] and e['returned_store']['desktop'],'no verified return')
    d=PRIVATE/'runs'/e['run'];v=P/f'out/validated/ios-{n}'
    check((v/'trial-args').read_text().splitlines()==['metal','--installed',e['installed_source']['package'],
          '--profile','panel','--rtc','--adaptive'],'wrong Metal trial')
    boot=unpack_xnup((d/'ios.xnup').read_bytes());cmd=boot['cmdline'][:-1].decode('ascii')
    check(set(boot)=={'kernel','cmdline','ramdisk','p1map'} and
          {'gpu=1','raphael_metal=1','ufs_write=0','ufs=0','wifi=0','adsp=0','modem=0'}<=set(cmd.split()) and
          digest(metal_probe.kernel())==e['kernel_sha256'],'different GPU kernel or storage profile')
    for key,path,field in (('kernel','kernel.macho','kernel_sha256'),('ramdisk','root-metal.apfs','root_sha256')):
        check(boot[key]==(v/path).read_bytes() and digest(v/path)==e[field],'staged payload mismatch')
    chunks=list(sequences(reads(d,d)))
    check(len(chunks)==1,'discontinuous GPU capture')
    text=chunks[0].decode('utf8','replace').replace('\r','')
    info={**parse(text),**metal_cross.parse(text)}
    if 'recipes' in info:
        # The APFS image can compress the executable. Use its input manifest.
        manifest=json.loads((ROOT/f'evidence/p1/metal-probe-inputs-{n}.json').read_bytes())
        check(manifest['root_sha256']==e['root_sha256'] and manifest['kernel_sha256']==e['kernel_sha256'],
              'probe not bound to original manifest')
        check(bool(manifest.get('blur_expected'))==('blur_readback' in info),'unexpected or missing blur workload')
        check(bool(manifest.get('surfaces_expected'))==('surfaces' in info),'missing IOSurface exercise')
        check(bool(manifest.get('device_notes_expected'))==('device_notes' in info.get('surfaces',{})),
              'wrong device configuration notes')
        check(bool(manifest.get('cross_expected'))==('interop' in info),'missing Metal to GLES comparison')
        if 'interop' in info:
            orig=json.loads((ROOT/'evidence/p1/gl-refresh-inputs-221.json').read_bytes())
            check(set(manifest['cross_sources'])==set(metal_probe.CROSS_SOURCES) and
                  all(manifest['files'].get(k)==orig['files'][v] for k,v in metal_probe.CROSS.items()) and
                  e['installed_source']['package']==orig['desktop_package'] and not manifest['desktop_modified'],
                  'changed GLES comparison input')
        check(bool(manifest.get('bidirectional_expected'))==('classifications' in info.get('surfaces',{})),
              'wrong IOSurface transfer directions')
        check(bool(manifest.get('triangle_expected'))==('mesh' in info.get('blur_readback',{})),
              'wrong blur geometry')
        check(bool(manifest.get('taps_expected'))==('per_pass' in info.get('blur_readback',{})),
              'unexpected or missing per-pass diagnostics')
    check(e['springboard_finished'] and e['coreanimation_fd640'] and 'panic(cpu' not in text,'desktop failed')
    result=dict(trial=n,run=d.name,kernel_sha256=e['kernel_sha256'],root_sha256=e['root_sha256'],
         bootline=bootline.observed(cmd,(d/'kernel.log').read_bytes()),returned_store=e['returned_store'],
         capture_sha256=hashlib.sha256(chunks[0]).hexdigest(),desktop_fd640=True,application_metal_verified=False,
         probe_started_after_desktop=text.find('System shell "com.apple.springboard" finished startup') in
            range(text.index('$ /redwood/bin/m2vtest ')),**info)
    write_json(ROOT/f'evidence/p1/metal-device-{n}.json',result)
    return result
if __name__=='__main__':
    os.umask(0o077)
    print(report(int(sys.argv[1])))
