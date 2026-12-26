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
static int p1_ui_fraction(id vc) {
    const char *key="presentationProgress";
    if(!p1_has(vc,key))return -1;
    Method m=class_getInstanceMethod(object_getClass(vc),sel_registerName(key));
    char buf[16]={0};
    if(!m || method_getNumberOfArguments(m)!=2)return -1;
    method_getReturnType(m,buf,sizeof(buf));
    if(strcmp(buf,"d"))return -1;
    double d=SEND(double,vc,key);
    return d>=0.0 && d<=1.0 ? (int)(d*1000000.0+0.5) : -1;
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
    id overlay=p1_obj(icons,"homeScreenOverlayController");
    id vc=p1_obj(overlay,"overlayViewController");
    id active=p1_obj(overlay,"activeSidebarViewController");
    int leading=(int)p1_ui_read(vc,"isFromLeading",1);
    int showing=(int)p1_ui_read(icons,"isShowingSidebar",1);
    id shield=p1_obj(overlay,"window");
    if(!shield)shield=p1_obj(vc,"viewIfLoaded");
    int hidden=(int)p1_ui_read(shield,"isHidden",1);
    int fraction=p1_ui_fraction(vc);
    int selected=active && active==p1_obj(icons,"todayViewController");
    int today=selected && leading==1 && hidden==0 && fraction==1000000;
    const char *reply=NULL;
    if(icons && manager && root && !moving && !editing && first>=0 && first<=page && page<=last) {
        if(locked==1)reply=P1_UI_PREFIX "locked";
        if(locked==0 && library==1 && leading==0 && hidden==0 && fraction==1000000)reply=P1_UI_PREFIX "open";
        if(locked==0 && library==0 && today)reply=P1_UI_PREFIX "today";
        if(locked==0 && covered==0 && library==0 && !today && fraction==0 && hidden==1)
            reply=page==last?P1_UI_PREFIX "last":P1_UI_PREFIX "page";
    }
    say("p1ui: state us=%llu lock=%d cover=%d open=%d move=%d edit=%d page=%lld max=%lld first=%lld ready=%d today=%d showing=%d leading=%d hidden=%d fraction=%d selected=%d\n",
        p1_ui_us(),locked,covered,library,moving,editing,page,last,first,!!reply,today,showing,leading,hidden,fraction,selected);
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
