/* Temporary timings. Only observe selectors verified in the 20F66 device
 * census. Each wrapper has the exact original signature and delegates once. */
static void p1_trace_result(const char *name, unsigned long long start) {
    unsigned long long end=p1_ui_us();
    static unsigned budget=180;
    if(end>start+400 && budget) {
        budget--;
        say("p1trace: %s start=%llu us=%llu\n",name,start,end-start);
    }
}
static IMP p1_trace_install(const char *className,const char *selector,const char *abi,IMP replacement) {
    Class cls=objc_getClass(className);
    if(!cls)return NULL;
    unsigned n=0;Method *methods=class_copyMethodList(cls,&n);
    IMP orig=NULL;
    for(unsigned i=0;i<n;i++) {
        Method m=methods[i];
        if(!strcmp(sel_getName(method_getName(m)),selector) && !strcmp(method_getTypeEncoding(m),abi)) {
            orig=method_setImplementation(m,replacement);break;
        }
    }
    free(methods);return orig;
}
#define P1_ZERO(tag) static void (*tag##_orig)(id,SEL); \
    static void tag(id obj,SEL s){unsigned long long t=p1_ui_us();tag##_orig(obj,s);p1_trace_result(#tag,t);}
#define P1_ONE(tag,type) static void (*tag##_orig)(id,SEL,type); \
    static void tag(id obj,SEL s,type arg){unsigned long long t=p1_ui_us();tag##_orig(obj,s,arg);p1_trace_result(#tag,t);}
#define P1_FACTORY(tag) static id (*tag##_orig)(id,SEL,id); \
    static id tag(id obj,SEL s,id arg){unsigned long long t=p1_ui_us();id v=tag##_orig(obj,s,arg);p1_trace_result(#tag,t);return v;}
P1_ZERO(layout)
P1_ZERO(will_layout)
P1_ZERO(flush)
P1_ZERO(stack_layout)
P1_ONE(will_appear,BOOL)
P1_ONE(did_appear,BOOL)
P1_ONE(pod_appear,BOOL)
P1_ONE(overscroll,BOOL)
P1_ONE(present,id)
P1_ONE(map_update,id)
P1_FACTORY(icon_create)
P1_FACTORY(library_setup)
#define P1_HOOK(fn,cls,selector,abi) do{fn##_orig=(__typeof__(fn##_orig))p1_trace_install(cls,selector,abi,(IMP)fn);ok+=!!fn##_orig;}while(0)
__attribute__((constructor)) static void p1_sb_trace_init(void) {
    const char *p=getprogname();
    if(!p || strcmp(p,"SpringBoard"))return;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,16*NSEC_PER_SEC),dispatch_get_main_queue(),^{
        int ok=0;
        P1_HOOK(layout,"SBHLibraryPodFolderView","_layoutSubviews","v16@0:8");
        P1_HOOK(will_layout,"SBHLibraryViewController","viewWillLayoutSubviews","v16@0:8");
        P1_HOOK(flush,"SBHLibraryViewController","_flushPendingLibraryCategoryMapUpdateIfNeeded","v16@0:8");
        P1_HOOK(stack_layout,"SBHLibraryCategoryStackView","layoutSubviews","v16@0:8");
        P1_HOOK(will_appear,"SBHLibraryViewController","viewWillAppear:","v20@0:8B16");
        P1_HOOK(did_appear,"SBHLibraryViewController","viewDidAppear:","v20@0:8B16");
        P1_HOOK(pod_appear,"SBHLibraryPodFolderController","viewWillAppear:","v20@0:8B16");
        P1_HOOK(overscroll,"SBHIconManager","_updateOverscrollModalLibraryForScrollToPresented:","v20@0:8B16");
        P1_HOOK(present,"SBIconController","libraryViewControllerWillPresent:","v24@0:8@16");
        P1_HOOK(map_update,"SBHLibraryViewController","_updateLibraryCategoryMap:","v24@0:8@16");
        P1_HOOK(icon_create,"SBHLibraryViewController","_createIconViewControllerForCategoryIdentifier:","@24@0:8@16");
        P1_HOOK(library_setup,"SBIconController","_setUpLibraryViewControllerForWindowScene:","@24@0:8@16");
        say("p1trace: installed=%d\n",ok);
    });
}
