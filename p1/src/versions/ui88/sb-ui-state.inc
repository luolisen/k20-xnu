/* RAM perf only. Only publish a coarse home-screen state. All UI reads
 * run on the main queue, with verified no-argument signatures. */
#define P1_UI_PREFIX "kg.edu.alan.k20.library."
static long long p1_ui_read(id obj,const char *name,int boolean) {
    if(!p1_has(obj,name))return -1;
    Method m=class_getInstanceMethod(object_getClass(obj),sel_registerName(name));
    if(!m || method_getNumberOfArguments(m)!=2)return -1;
    char type[16]={0};
    method_getReturnType(m,type,sizeof(type));
    if(boolean && !strcmp(type,"B"))return !!SEND(BOOL,obj,name);
    if(!boolean && !strcmp(type,"q"))return SEND(long long,obj,name);
    if(!boolean && !strcmp(type,"Q")) {
        unsigned long long n=SEND(unsigned long long,obj,name);
        return n<INT_MAX?(long long)n:-1;
    }
    return -1;
}
static void p1_query_home(void) {
#ifdef P1_DRAIN_TRACE
    P1_DRAIN_TRACE();
#endif
    id lock=p1_obj((id)objc_getClass("SBLockScreenManager"),"sharedInstanceIfExists");
    id icons=p1_obj((id)objc_getClass("SBIconController"),"sharedInstanceIfExists");
    id manager=p1_obj(icons,"iconManager"),root=p1_obj(manager,"rootFolderController");
    int locked=(int)p1_ui_read(lock,"isUILocked",1);
    int covered=(int)p1_ui_read(icons,"areHomeScreenIconsOccluded",1);
    int library=(int)p1_ui_read(icons,"isMainDisplayLibraryViewVisible",1);
    int moving=(int)p1_ui_read(root,"isScrolling",1),editing=(int)p1_ui_read(manager,"isEditing",1);
    long long page=p1_ui_read(root,"currentPageIndex",0),last=p1_ui_read(root,"maximumPageIndex",0);
    long long first=p1_ui_read(root,"firstIconPageIndex",0);
    const char *reply=NULL;
    if(icons && manager && root && !moving && !editing && first>=0 && first<=page && page<=last) {
        if(locked==1)reply=P1_UI_PREFIX "locked";
        if(locked==0 && library==1)reply=P1_UI_PREFIX "open";
        if(locked==0 && covered==0 && library==0)
            reply=page==last?P1_UI_PREFIX "last":P1_UI_PREFIX "page";
    }
    say("p1ui: state us=%llu lock=%d cover=%d open=%d move=%d edit=%d page=%lld max=%lld first=%lld ready=%d\n",
        p1_ui_us(),locked,covered,library,moving,editing,page,last,first,!!reply);
    if(reply)(void)notify_post(reply);
}
__attribute__((constructor)) static void p1_sb_ui_init(void) {
    if(!getprogname() || strcmp(getprogname(),"SpringBoard"))return;
    static int token;
    uint32_t status=notify_register_dispatch(P1_UI_PREFIX "query",&token,dispatch_get_main_queue(),^(int t){
        (void)t;p1_query_home();
    });
    say("p1ui: query registration=%u\n",status);
}
