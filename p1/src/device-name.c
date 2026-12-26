/* Report only presence and match flags. Do not log user-chosen names.
 * Initialize missing SC names only on a checked test or store volume. MobileGestalt may
 * supply a generic model fallback before SystemConfiguration has a name.
 * SC symbols are checked on the actual 20F66 image before each operation. */
#include <CoreFoundation/CoreFoundation.h>
#include <dlfcn.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <sys/mount.h>
#include <sys/sysctl.h>
#include "name-profile.h"
extern CFTypeRef MGCopyAnswer(CFStringRef);
typedef CFTypeRef (*create_fn)(CFAllocatorRef,CFStringRef,CFStringRef);
typedef CFStringRef (*name_fn)(CFTypeRef,CFStringEncoding *);
typedef CFStringRef (*host_fn)(CFTypeRef);
typedef Boolean (*apply_fn)(CFTypeRef);
typedef Boolean (*computer_fn)(CFTypeRef,CFStringRef,CFStringEncoding);
typedef Boolean (*local_fn)(CFTypeRef,CFStringRef);
typedef CFTypeRef (*value_fn)(CFTypeRef,CFStringRef);
typedef Boolean (*lock_fn)(CFTypeRef,Boolean);
typedef int (*error_fn)(void);
/* Look only below the documented System key. The dynamic store can lag
 * preferences. Never replace a nonempty value, including an unfamiliar type. */
struct saved_names { unsigned computer,host,depth,invalid,visits; };
static void inspect_entry(const void *key,const void *value,void *arg) {
    struct saved_names *s=arg;
    if (++s->visits>256 || s->depth>8 || CFGetTypeID(key)!=CFStringGetTypeID()) {
        s->invalid=1;return;
    }
    unsigned *slot=CFEqual(key,CFSTR("ComputerName"))?&s->computer:
                   CFEqual(key,CFSTR("LocalHostName"))?&s->host:NULL;
    if (slot) {
        if (*slot || CFGetTypeID(value)!=CFStringGetTypeID()) {s->invalid=1;return;}
        *slot=CFEqual(value,CFSTR("Raphael"))?2:1;
    } else if (CFGetTypeID(value)==CFDictionaryGetTypeID()) {
        s->depth++;
        CFDictionaryApplyFunction(value,inspect_entry,s);
        s->depth--;
    }
}
static struct saved_names read_preferences(CFTypeRef p,value_fn get,error_fn error) {
    struct saved_names saved={0};
    if (!p || !get || !error) {saved.invalid=1;return saved;}
    CFTypeRef v=get(p,CFSTR("System"));
    if (!v) saved.invalid=error()!=1004; /* kSCStatusNoKey, 16.5 SDK */
    else if (CFGetTypeID(v)==CFDictionaryGetTypeID()) CFDictionaryApplyFunction(v,inspect_entry,&saved);
    else saved.invalid=1;
    return saved;
}
static int default_only(CFTypeRef assigned,CFTypeRef model) {
    if (!assigned)return 1;
    if (CFGetTypeID(assigned)!=CFStringGetTypeID())return 0;
    return !CFStringGetLength((CFStringRef)assigned) || CFEqual(assigned,CFSTR("iPhone")) ||
        CFEqual(assigned,CFSTR("Raphael")) || (model && CFEqual(assigned,model));
}
static int status(CFTypeRef v) {
    if (!v)return 0;
    int result=CFGetTypeID(v)==CFStringGetTypeID() && CFStringGetLength((CFStringRef)v)>0?
        (CFEqual(v,CFSTR("Raphael"))?2:1):0;
    CFRelease(v);
    return result;
}
static int store_profile(const struct statfs *fs) {
    char args[1024]={0};size_t len=sizeof(args)-1;
    if (strcmp(fs->f_mntonname,"/private/var") || strcmp(fs->f_fstypename,"hfs") ||
        strcmp(fs->f_mntfromname,"/dev/ufs_darwin_data") || fs->f_bsize!=4096 ||
        (fs->f_flags&MNT_RDONLY) || !(fs->f_flags&MNT_JOURNALED) ||
        sysctlbyname("kern.bootargs",args,&len,NULL,0) || !len || len>=sizeof(args)) return 0;
    return p1_name_profile(args,fs->f_blocks);
}
static int fresh(void) {
    execl("/redwood/bin/device-name","device-name","verify",(char *)NULL);
    puts("p1name: exec verification failed");return 1;
}
int main(int argc,char **argv) {
    int grant=argc==2 && !strcmp(argv[1],"initialize-ram");
    int store=argc==2 && !strcmp(argv[1],"initialize-store");
    int verify=argc==2 && !strcmp(argv[1],"verify");
    if (argc!=1 && !grant && !store && !verify) return 2;
    setvbuf(stdout,NULL,_IONBF,0);
    void *lib=dlopen("/System/Library/Frameworks/SystemConfiguration.framework/SystemConfiguration",RTLD_LAZY|RTLD_LOCAL);
    if (!lib){puts("p1name: framework=0");return 1;}
    name_fn getname=(name_fn)dlsym(lib,"SCDynamicStoreCopyComputerName");
    host_fn gethost=(host_fn)dlsym(lib,"SCDynamicStoreCopyLocalHostName");
    create_fn create=(create_fn)dlsym(lib,"SCPreferencesCreate");
    computer_fn setname=(computer_fn)dlsym(lib,"SCPreferencesSetComputerName");
    local_fn sethost=(local_fn)dlsym(lib,"SCPreferencesSetLocalHostName");
    apply_fn commit=(apply_fn)dlsym(lib,"SCPreferencesCommitChanges");
    apply_fn apply=(apply_fn)dlsym(lib,"SCPreferencesApplyChanges");
    value_fn get=(value_fn)dlsym(lib,"SCPreferencesGetValue");
    error_fn error=(error_fn)dlsym(lib,"SCError");
    lock_fn lock=(lock_fn)dlsym(lib,"SCPreferencesLock");
    apply_fn unlock=(apply_fn)dlsym(lib,"SCPreferencesUnlock");
    if (verify) {
        CFTypeRef p=create?create(NULL,CFSTR("Raphael readback"),NULL):NULL;
        struct saved_names v=read_preferences(p,get,error);
        int d1=getname?status(getname(NULL,NULL)):0,d2=gethost?status(gethost(NULL)):0;
        int assigned=status(MGCopyAnswer(CFSTR("UserAssignedDeviceName")));
        printf("p1name: fresh valid=%u computer=%u host=%u dynamic=%d local=%d assigned=%d\n",
            !v.invalid,v.computer,v.host,d1,d2,assigned);
        if (p)CFRelease(p);
        return v.invalid?1:0;
    }
    struct statfs fs={0};
    int ram=!statfs("/private/var",&fs) && !strcmp(fs.f_fstypename,"ramfs") && !strcmp(fs.f_mntonname,"/private/var");
    int bus=store?store_profile(&fs):0;
    if (store) {
        printf("p1name: store bus=%d checked=%d\n",bus,bus!=0);
        if (!bus)return 1;
        CFTypeRef p=create?create(NULL,CFSTR("Raphael existing"),NULL):NULL;
        struct saved_names v=read_preferences(p,get,error);
        if (p)CFRelease(p);
        printf("p1name: existing valid=%u computer=%u host=%u\n",!v.invalid,v.computer,v.host);
        if (v.invalid || v.computer || v.host)return fresh();
    }
    int writable=create && setname && sethost && apply && commit && lock && unlock && get && error;
    printf("p1name: framework=1 read=%u write=%u ramfs=%u grant=%u\n",!!(getname && gethost),writable,ram,grant || bus);
    if (!getname || !gethost)return 1;
    int prior_empty=0;
    for(unsigned i=0;i<6;i++) {
        int computer=status(getname(NULL,NULL)),host=status(gethost(NULL));
        CFTypeRef assigned=MGCopyAnswer(CFSTR("UserAssignedDeviceName"));
        CFTypeRef product=MGCopyAnswer(CFSTR("DeviceName"));
        int generic=default_only(assigned,product);
        int mg=status(assigned),model=status(product);
        int empty=generic && !computer && !host;
        printf("p1name: sample=%u computer=%d host=%d assigned=%d model=%d\n",i,computer,host,mg,model);
        printf("p1name: check=%u fallback=%u empty=%u\n",i,generic,empty);
        if (i==1 && ((grant && ram) || bus) && writable && prior_empty && empty) {
            CFTypeRef p=create(NULL,CFSTR("Raphael setup"),NULL);
            int locked=p && lock(p,false);
            struct saved_names v=read_preferences(p,get,error);
            int eligible=locked && !v.invalid && !v.computer && !v.host;
            if (eligible && bus) {
                CFTypeRef cur=MGCopyAnswer(CFSTR("UserAssignedDeviceName"));
                CFTypeRef model=MGCopyAnswer(CFSTR("DeviceName"));
                eligible=default_only(cur,model) && !status(getname(NULL,NULL)) && !status(gethost(NULL));
                if (cur)CFRelease(cur);
                if (model)CFRelease(model);
            }
            printf("p1name: locked=%u valid=%u computer=%u host=%u eligible=%u\n",
                    locked,!v.invalid,v.computer,v.host,eligible);
            int name=eligible && setname(p,CFSTR("Raphael"),kCFStringEncodingUTF8);
            int local=name && sethost(p,CFSTR("Raphael"));
            int written=local && commit(p);
            int applied=written && apply(p);
            if (locked) printf("p1name: unlocked=%u\n",!!unlock(p));
            printf("p1name: created=%u name=%u local=%u committed=%u applied=%u\n",!!p,name,local,written,applied);
            if(p)CFRelease(p);
        }
        if (bus && i>=1)return fresh();
        prior_empty=empty;
        if(i<5)sleep(7);
    }
    return 0;
}
