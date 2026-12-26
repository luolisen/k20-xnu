
/* Performance build only. Enumerate loaded class/selector names and ABI types
 * after first launch. Never visit instance contents or application records. */
static void
p1_library_methods(Class cls,int meta)
{
    const char *name=class_getName(cls);
    int broad=!strcmp(name,"SBIconController") || !strcmp(name,"SBHIconManager") ||
        !strcmp(name,"SBRootFolderController") || !strcmp(name,"SBRootFolderView") ||
        !strcmp(name,"SBRootFolderViewController") || !strcmp(name,"SBIconManager");
    int library=!strncmp(name,"SB",2) && strstr(name,"Library")!=NULL;
    if (!broad && !library) return;
    unsigned n=0;
    Method *methods=class_copyMethodList(meta?object_getClass((id)cls):cls,&n);
    for (unsigned j=0;j<n;j++) {
        Method m=methods[j];const char *s=sel_getName(method_getName(m));
        if (broad && !strcasestr(s,"library") && !strcasestr(s,"sharedinstance") &&
                !strcasestr(s,"iconmanager") && !strcasestr(s,"rootfolder") && !strcasestr(s,"prewarm")) continue;
        if (library && !strcasestr(name,"controller") && !strcasestr(name,"manager") &&
                !strcasestr(name,"coordinator") && !strcasestr(name,"presenter") && !strcasestr(name,"view")) continue;
        if (library && !strcasestr(s,"load") && !strcasestr(s,"appear") && !strcasestr(s,"initialize") &&
                !strcasestr(s,"prepar") && !strcasestr(s,"create") && !strcasestr(s,"prewarm") &&
                !strcasestr(s,"layout") && !strcasestr(s,"library") && !strcasestr(s,"sharedinstance") &&
                !strcasestr(s,"configure") && !strcasestr(s,"transition")) continue;
        say("p1sb: %s %c%s %s\n",name,meta?'+':'-',s,method_getTypeEncoding(m));
    }
    free(methods);
}
static void
p1_library_census(void)
{
    unsigned n=0;Class *classes=objc_copyClassList(&n);
    if(!classes){say("p1sb: no classes\n");return;}
    for(unsigned i=0;i<n;i++) {
        p1_library_methods(classes[i],0);
        p1_library_methods(classes[i],1);
    }
    free(classes);say("p1sb: census completed %u\n",n);
}
__attribute__((constructor))
static void
p1_sb_profile(void)
{
    const char *p=getprogname();
    if(!p || strcmp(p,"SpringBoard"))return;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,14*NSEC_PER_SEC),dispatch_get_main_queue(),^{
        p1_library_census();
    });
}
