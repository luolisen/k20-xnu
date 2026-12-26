"""Pin a preview or UI diagnostic to the currently installed kernel, without
changing the active build output. Other device experiments use the new build.
"""
import sys
from snapshot import check
from pack_ram import S
from ios_images import digest
VARIANTS=('camcycle','camgesture','camwatch','perf')
def selected(variant,package):
    check(variant in VARIANTS and package,'only a camera or desktop measurement')
    import store_package as pkg,store_dev
    state=store_dev.last(package)
    folder,meta=pkg.verify(package,False)
    path=folder/'kernel.macho'
    check(state['package']==meta['run']==package and digest(path)==meta['record']['kernel_sha256'],
          'kernel differs from selected package')
    return path
def snapshot(variant,args):
    if variant=='metal':
        import metal_probe
        check(len(args)==6 and args[0]=='--installed' and args[2:]==['--profile','panel','--rtc','--adaptive'],
              'dedicated RAM Metal profile required')
        metal_probe.preflight()
        return metal_probe.kernel()
    if '--installed-kernel' not in args:return S/'build/artifacts/kernel.macho'
    check(args.count('--installed-kernel')==args.count('--installed')==1 and
          args.index('--installed')+1<len(args),'explicit installed package required')
    return selected(variant,args[args.index('--installed')+1])
if __name__=='__main__':print(snapshot(sys.argv[1],sys.argv[2:]))
