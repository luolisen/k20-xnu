/* A closed, read-only namespace for the SDSP. There is no host open(),
 * device node, metadata write or path passed to the AP filesystem. */
#ifndef P1_SREG_H
#define P1_SREG_H
#include "p1-slpi-image.h"
#include "p1-ssc-wire.h"
#define P1_REG_COUNT 204u
#define P1_SOC_COUNT 6u
#define P1_REG_RECORD 128u
#define P1_REG_HEADER 24u
#define P1_REG_PATH 256u
enum {P1_REG_NONE,P1_REG_CAL,P1_REG_CONFIG,P1_REG_INFO,P1_REG_CONTROL,P1_REG_SOC};
struct p1_reg_entry {
    const char *name;
    const uint8_t *data;
    unsigned size,group;
};
struct p1_registry {
    struct p1_reg_entry rows[P1_REG_COUNT+P1_SOC_COUNT];
    unsigned count,format,id,revision,platform,version,subtype;
    char soc[P1_SOC_COUNT][32];
};
static bool
p1_reg_basename(const char *name,unsigned size)
{
    if (!size || size>111) return false;
    for (unsigned i=0;i<size;i++) {
        unsigned c=(uint8_t)name[i];
        if (c=='_' || (c>='0' && c<='9') || (c>='a' && c<='z') || (c>='A' && c<='Z')) continue;
        if (!i || (c!='.' && c!='-')) return false;
    }
    return true;
}
static bool
p1_reg_parse(struct p1_registry *r,const uint8_t *raw,uint64_t bytes)
{
    if (!r) return false;
    memset(r,0,sizeof(*r));
    if (!raw || bytes<P1_REG_HEADER || memcmp(raw,"P1SRG001",8) || p1_s32(raw+20) ||
        p1_s32(raw+8)!=P1_REG_COUNT || p1_s32(raw+12)>524288u ||
        bytes!=P1_REG_HEADER+P1_REG_COUNT*P1_REG_RECORD+p1_s32(raw+12) ||
        p1_slpi_crc(raw+P1_REG_HEADER,(unsigned)bytes-P1_REG_HEADER)!=p1_s32(raw+16)) return false;
    const uint8_t *body=raw+P1_REG_HEADER+P1_REG_COUNT*P1_REG_RECORD;
    uint32_t consumed=0,total=p1_s32(raw+12),counts[5]={0};
    for (unsigned i=0;i<P1_REG_COUNT;i++) {
        const uint8_t *entry=raw+P1_REG_HEADER+i*P1_REG_RECORD;
        unsigned group=p1_s32(entry),pos=p1_s32(entry+4),size=p1_s32(entry+8),len=p1_s32(entry+12);
        const char *name=(const char *)(entry+16);
        if (!group || group>4 || pos!=consumed || pos>total || size>total-pos || size>61440 ||
            !p1_reg_basename(name,len)) return false;
        for (unsigned j=len;j<112;j++) if (name[j]) return false;
        if ((!size && group!=4 && !(group==1 && !strcmp(name,"sensors_registry"))) ||
            (group==2 && (len<6 || strcmp(name+len-5,".json"))) ||
            (group==3 && strcmp(name,"sns_reg_config")) ||
            (group==4 && strcmp(name,"sns_reg_version") && strcmp(name,"sns_reg_ctrl") &&
             strcmp(name,"file1") && strcmp(name,"file2"))) return false;
        if (i && (r->rows[i-1].group>group ||
                 (r->rows[i-1].group==group && strcmp(r->rows[i-1].name,name)>=0))) return false;
        r->rows[i]=(struct p1_reg_entry){name,body+pos,size,group};
        counts[group]++;consumed+=size;
    }
    if (consumed!=total || counts[1]!=158 || counts[2]!=41 || counts[3]!=1 || counts[4]!=4) return false;
    r->count=P1_REG_COUNT;
    return true;
}
/* Only the six fields in the handset's sns_reg_config. Offsets and string
 * table come from MiCode socinfo_v0_6. Read neither serial nor build ID. */
static bool
p1_reg_soc(struct p1_registry *r,const uint32_t words[6])
{
    static const char *const keys[]={"hw_platform","platform_subtype","platform_subtype_id","platform_version","soc_id","revision"};
    static const char *const names[]={"Unknown","charm","strange","strange_2a","Invalid"};
    if (!r || !words || r->count!=P1_REG_COUNT) return false;
    r->format=words[0];r->id=words[1];r->revision=words[2];r->platform=words[3];r->version=words[4];r->subtype=words[5];
    if (r->format<6 || r->format>65535 || r->id!=339 || r->revision!=0x20002 || r->platform!=40) return false;
    snprintf(r->soc[0],32,"RAPHAEL\n");
    snprintf(r->soc[1],32,"%s\n",names[r->subtype<4?r->subtype:4]);
    snprintf(r->soc[2],32,"%u\n",r->subtype);
    snprintf(r->soc[3],32,"%u\n",r->version);
    snprintf(r->soc[4],32,"%u\n",r->id);
    snprintf(r->soc[5],32,"%u.%u\n",r->revision>>16,r->revision&65535);
    for (unsigned i=0;i<P1_SOC_COUNT;i++)
        r->rows[r->count++]=(struct p1_reg_entry){keys[i],(const uint8_t *)r->soc[i],
            (unsigned)strlen(r->soc[i]),P1_REG_SOC};
    return true;
}
struct p1_reg_path {unsigned folder;const char *leaf;};
static bool
p1_reg_lookup(const char *path,struct p1_reg_path *out)
{
    static const struct {const char *path;unsigned group;} roots[]={
        {"mnt/vendor/persist/sensors/registry/registry",P1_REG_CAL},
        {"persist/sensors/registry/registry",P1_REG_CAL},
        {"system/vendor/etc/sensors/registry/config",P1_REG_CONFIG},
        {"vendor/etc/sensors/registry/config",P1_REG_CONFIG},
        {"system/vendor/etc/sensors/config",P1_REG_CONFIG},
        {"vendor/etc/sensors/config",P1_REG_CONFIG},
        {"mnt/vendor/persist/sensors/registry",P1_REG_CONTROL},
        {"persist/sensors/registry",P1_REG_CONTROL},
        {"system/vendor/etc/sensors",P1_REG_INFO},
        {"vendor/etc/sensors",P1_REG_INFO},
        {"sys/devices/soc0",P1_REG_SOC}
    };
    if (!path || !out || !*path) return false;
    if (*path=='/') path++;
    unsigned size=(unsigned)strlen(path);
    if (!size || size>=P1_REG_PATH) return false;
    for (unsigned i=0;i<sizeof(roots)/sizeof(*roots);i++) {
        unsigned n=(unsigned)strlen(roots[i].path);
        if (size<n || memcmp(path,roots[i].path,n) || (size>n && path[n]!='/')) continue;
        const char *leaf=path+n+(size>n);
        if (*leaf && !p1_reg_basename(leaf,(unsigned)strlen(leaf))) return false;
        *out=(struct p1_reg_path){roots[i].group,leaf};
        return true;
    }
    return false;
}
static const struct p1_reg_entry *
p1_reg_find(const struct p1_registry *r,const struct p1_reg_path *path)
{
    if (!r || !path || !path->leaf || !*path->leaf || r->count>P1_REG_COUNT+P1_SOC_COUNT) return NULL;
    for (unsigned i=0;i<r->count;i++) if (r->rows[i].group==path->folder && !strcmp(path->leaf,r->rows[i].name)) return r->rows+i;
    return NULL;
}
#endif
