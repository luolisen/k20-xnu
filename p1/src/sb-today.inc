/* RAM evaluation. Let the existing, off-screen Today controller build
 * its own view once. Never add it to a parent or inspect a widget. */
static void p1_prepare_today(void) {
    id icons=p1_obj((id)objc_getClass("SBIconController"),"sharedInstanceIfExists");
    id overlay=p1_obj(icons,"homeScreenOverlayController"),vc=p1_obj(overlay,"overlayViewController");
    id shield=p1_obj(overlay,"window");
    if(!shield)shield=p1_obj(vc,"viewIfLoaded");
    id today=p1_obj(icons,"todayViewController");
    Class expected=objc_getClass("SBTodayViewController");
    int loaded=p1_prep_bool(today,"isViewLoaded");
    int still=p1_prep_still(icons,overlay,vc,shield);
    if(!expected || !today || !still || loaded!=0 ||
       !p1_has(today,"isKindOfClass:") || !SEND1(BOOL,today,"isKindOfClass:",Class,expected) ||
       today!=p1_obj(vc,"leadingSidebarViewController") || today==p1_obj(overlay,"activeSidebarViewController") ||
       !p1_prep_type(today,"loadViewIfNeeded","v@:")) {
        say("p1today: skipped found=%d loaded=%d still=%d\n",!!today,loaded,still);return;
    }
    unsigned long long start=p1_ui_us();
    SEND(void,today,"loadViewIfNeeded");
    unsigned long long loaded_at=p1_ui_us();
    id view=p1_obj(today,"viewIfLoaded");
    if(view && !p1_obj(view,"window") && p1_prep_type(view,"layoutIfNeeded","v@:"))
        SEND(void,view,"layoutIfNeeded");
    unsigned long long end=p1_ui_us();
    say("p1today: loaded=%d detached=%d still=%d us=%llu load=%llu layout=%llu\n",
        p1_prep_bool(today,"isViewLoaded"),view && !p1_obj(view,"window"),
        p1_prep_still(icons,overlay,vc,shield),start,loaded_at-start,end-loaded_at);
}
__attribute__((constructor)) static void p1_today_init(void) {
    if(!getprogname() || strcmp(getprogname(),"SpringBoard"))return;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,20*NSEC_PER_SEC),dispatch_get_main_queue(),^{
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,3*NSEC_PER_SEC),dispatch_get_main_queue(),^{
            p1_prepare_today();
        });
    });
}
