"""Anonymous Store traffic and public catalog checks on a disposable RAM system."""
from pathlib import Path
import argparse,mmap,os,plistlib
from snapshot import ROOT,PRIVATE,check
from pack_ram import P
from ios_images import digest

C=Path('/Volumes/K20P1Build/build')
SYSTEM=C/'sysimage/rootfs'
JOBS=ROOT/'p1/src/rc-catalog'
BINARY=P/'out/probes/catalog'
JOBS_EXPECTED=b'''/redwood/bin/hello_dyn K20-P1-catalog
/redwood/bin/radio-state &
/redwood/bin/catalog path &
/redwood/bin/rwtouch wait 82 swipe 0.5 0.995 0.50 0.35 290
/redwood/bin/rwtouch wait 5
/redwood/bin/catalog open
/redwood/bin/rwtouch wait 55
/redwood/bin/catalog storefront &
'''
SERVICES=('appstored','itunesstored','storekitd','amsaccountsd','accountsd','appleaccountd','akd','trustd',
          'nsurlsessiond','mobileactivationd','identityservicesd','appstorecomponentsd','apsd')
ACCOUNT=JOBS.with_name('rc-account')
PANEL_JOBS=JOBS_EXPECTED+b'/redwood/bin/rwtouch wait 12\n/redwood/bin/catalog account\n'
PANE=b'prefs:root=APPLE_ACCOUNT'
SENSITIVE=SERVICES+('securityd','backboardd','bluetoothd','AuthenticationServicesCore.AuthenticationServicesAgent',
                    'online-auth-agent.xpc','CoreAuthentication.daemon')
def private_args(args,kernel):
    fields=args.split()
    keys=[k.split('=')[0] for k in fields]
    check(len(set(keys))==len(keys) and all(k in fields for k in ('ufs_write=0','p1_join=1','cam=5','wifi=1','modem=0'))
          and not set(keys).intersection(('p1_ui_guard','touch_lat','var_hfs','p1_bus','loader_return_after','rec_secs'))
          and b'p1ui-owner: touch tracing off' in kernel.read_bytes(),'guarded RAM input without touch coordinates required')
    return args+' p1_ui_guard=2'
def check_pane(tree):
    cache=C/'sysimage/20F66__iPhone10,3_6/dyld_shared_cache_arm64.05'
    with cache.open('rb') as f,mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as m:
        check(m.find(PANE+b'\0')>=0,'not a registered Settings route in 20F66')
    app=C/'userland/sysroot-radio/Applications/Preferences.app'
    meta=plistlib.loads((app/'Info.plist').read_bytes())
    check(meta['CFBundleIdentifier']=='com.apple.Preferences' and (app/meta['CFBundleExecutable']).is_file()
          and PANE in (tree/'bin/catalog').read_bytes(),'missing native Settings route')
def quiet_jobs(tree,write=False):
    for label in SENSITIVE:
        p=tree/'LaunchDaemons'/('com.apple.'+label+'.plist')
        if not p.is_file():continue
        check(p.resolve()==p,'unexpected job link')
        j=plistlib.loads(p.read_bytes())
        prev=p.read_bytes()
        for key in ('StandardErrorPath','StandardOutPath'):
            if key in j:j[key]='/dev/null'
        e=j.get('EnvironmentVariables',{})
        e.pop('OS_ACTIVITY_DT_MODE',None)
        if j!=plistlib.loads(prev):
            check(write and label!='identityservicesd','unexpected console diagnostics in '+label)
            check(p.stat().st_nlink==1,'refuse shared job')
            p.write_bytes(plistlib.dumps(j,fmt=plistlib.FMT_BINARY))
            p.chmod(0o644)
def inventory(tree):
    info=plistlib.loads((SYSTEM/'Applications/AppStore.app/Info.plist').read_bytes())
    check(info['CFBundleIdentifier']=='com.apple.AppStore' and 'itms-apps' in [
        u for d in info['CFBundleURLTypes'] for u in d['CFBundleURLSchemes']] and
        (SYSTEM/'Applications/AppStore.app'/info['CFBundleExecutable']).is_file(),'no App Store URL registration')
    services={}
    for service in SERVICES:
        name='com.apple.'+service+'.plist'
        path=tree/'LaunchDaemons'/name
        stock=SYSTEM/'System/Library/LaunchDaemons'/name
        s=dict(in_stock=stock.is_file(),staged=path.is_file())
        if path.is_file():
            check(path.resolve()==path,'unsafe service entry')
            job=plistlib.loads(path.read_bytes())
            exe=job.get('Program') or job.get('ProgramArguments',[None])[0]
            check(exe and exe[0]=='/' and '..' not in Path(exe).parts,'invalid service')
            program=C/'userland/sysroot-radio'/exe.lstrip('/')
            if service=='identityservicesd':program=tree/'identityservicesd.app/identityservicesd'
            s.update(program_present=program.is_file(),mach_services=len(job.get('MachServices',{})),
                 disabled=bool(job.get('Disabled')),job_sha256=digest(path))
        services[service]=s
    return services

def verify(tree,expected,account=False):
    action=tree/'etc/rc.jobs';probe=tree/'bin/catalog'
    check(os.path.lexists(probe)==expected,'catalog probe selection mismatch')
    import ids_bundle,catalog_stock
    stock=catalog_stock.selected(tree)
    if stock:
        check(expected and not account,'stock service is restricted to the anonymous catalog')
        catalog_stock.check_files(tree);quiet_jobs(tree)
    ids=os.path.lexists(tree/ids_bundle.REL.name)
    check(ids==os.path.lexists(tree/'LaunchDaemons'/ids_bundle.PLIST.name) and (not ids or expected) and
          (not account or ids),'partial or misplaced account services')
    if ids:ids_bundle.validate(tree)
    if not expected:
        check(b'/redwood/bin/catalog' not in action.read_bytes(),'unrequested catalog actions')
        return
    if account:
        check_pane(tree);quiet_jobs(tree)
    check(action.resolve()==action and JOBS.read_bytes()==JOBS_EXPECTED and
          action.read_bytes()==(ACCOUNT.read_bytes() if account else JOBS_EXPECTED) and
          (not account or action.read_bytes()==PANEL_JOBS) and
          probe.is_file() and probe.resolve()==probe and digest(probe)==digest(BINARY) and
          all((tree/'bin'/k).is_file() and not (tree/'bin'/k).is_symlink() for k in ('rwtouch','battery_test','radio-state'))
          and not any(os.path.lexists(tree/s) for s in ('bin/av-mic','bin/stream-test','bin/radio-open','fw/raphael-oem-lift',
              'fw/raphael-hall.bin','lib/libhakios.store.dylib')),'incorrect catalog diagnostics')
    blob=probe.read_bytes()
    if b'P1store: begin=' in blob:
        check(stock and not account and all(k in blob for k in (
            b'P1product: begin=',b'P1store: api=',b'P1store: finished=',b'libswift_Concurrency.dylib',
            b'8StoreKit10StorefrontV7current',b'_p1_current_storefront')),
            'incomplete asynchronous storefront helper')
    if b'P1product: begin=' in blob:
        check(stock and ids and not account and
            all(k in blob for k in (b'P1gate: phase=',b'P1bag: round=',b'SKStoreProductViewController',
                b'loadProductWithParameters:completionBlock:',b'SKStoreProductParameterITunesItemIdentifier')) and
            not any(k in blob for k in (b'addPayment:',b'restoreCompletedTransactions',b'addTransactionObserver:',
                b'presentViewController:animated:completion:',b'purchaseWithOptions:')),
            'unexpected product lookup program')
    check(all(v in blob for v in (b'P1catalog:',b'kern.hakios.p1_ui_taken',b'itms-apps://apps.apple.com/app/id361309726',
         b'https://bag.itunes.apple.com/bag.xml',b'https://itunes.apple.com/lookup?id=361309726',b'SKPaymentQueue')),
         'missing public catalog path')
    inv=inventory(tree)
    for k in ('appstored','itunesstored','akd','accountsd','amsaccountsd','storekitd'):
        check(inv[k]['staged'] and inv[k]['program_present'] and not inv[k]['disabled'],'missing '+k)
    return inv

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--prepare',type=Path,required=True)
    tree=ap.parse_args().prepare.absolute()
    account=(tree/'etc/rc.jobs').read_bytes()==PANEL_JOBS
    import catalog_stock
    check(tree==C/'userland/root-audio' and tree.resolve()==tree and
          (account or (catalog_stock.selected(tree) and (tree/'etc/rc.jobs').read_bytes()==JOBS_EXPECTED)),
          'only an uncredentialed RAM test tree')
    quiet_jobs(tree,True)
    inv=verify(tree,True,account)
    print('Guarded catalog,',sum(d['staged'] and d.get('program_present',False) for d in inv.values()),'resident/overlaid service programs')
