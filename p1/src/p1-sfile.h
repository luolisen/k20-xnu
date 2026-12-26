/* Narrow FastRPC reverse listener. The message layouts are checked against
 * linux-msm/hexagonrpc 3702396 (localctl, listener, iobuffer and apps_std).
 * A request names an entry of the validated in-RAM index, never an AP path. */
#ifndef P1_SFILE_H
#define P1_SFILE_H
#include "p1-sreg.h"
#define P1_SF_MAX 61440u
#define P1_SF_REPLY 62000u
#define P1_SF_FD 64u
#define P1_SF_DIRS 8u
#define P1_SF_LIMIT 8192u
enum {P1_SF_OK=0,P1_SF_FAIL=1,P1_SF_NOMEM=2,P1_SF_BAD=14,P1_SF_UNSUPPORTED=20,P1_SF_SHORT=38};
struct p1_sf_buf {const uint8_t *data;unsigned n;};
struct p1_sf_file {unsigned fd,offset;const struct p1_reg_entry *entry;};
struct p1_sf_dir {uint64_t token;unsigned group,at;};
struct p1_sfiles {
    struct p1_registry reg;
    struct p1_sf_file file[P1_SF_FD];
    struct p1_sf_dir dir[P1_SF_DIRS];
    uint8_t reply[P1_SF_REPLY];
    unsigned length,requests,success,interface,unsupported,malformed,failed,denied,missing;
    unsigned files,closed,reads,read_bytes,dirs,dir_closed,entries,stats,seeks,seek_errors;
    unsigned accessed[6],methods[32],first_error,first_handle,first_method,first_nin,first_nout,first_size;
    unsigned denied_write,write_group[6],read_denied[3];
    unsigned control_ops,aliases,unknown_name,marked,subcode,first_subcode;
};
static bool
p1_sf_decode(struct p1_sf_buf *parts,unsigned count,unsigned out,const uint8_t *buf,unsigned bytes)
{
    if (!buf || !parts || bytes>256 || !count || count>5 || out>2) return false;
    unsigned pos=0;
    for (unsigned j=0;j<count;j++) {
        if (bytes-pos<4) return false;
        unsigned n=p1_s32(buf+pos);pos+=4;
        if (n) pos=(pos+7)&~7u;
        if (pos>bytes || n>bytes-pos) return false;
        parts[j]=(struct p1_sf_buf){buf+pos,n};
        pos+=n;
    }
    /* Some listeners append one output length per output buffer. No
     * address or allocation is derived from these optional hints. */
    return bytes==pos || bytes-pos==4*out;
}
static const char *
p1_sf_string(struct p1_sf_buf v)
{
    if (!v.data || !v.n || v.n>P1_REG_PATH || v.data[v.n-1]) return NULL;
    for (unsigned i=0;i+1<v.n;i++) if (v.data[i]<32 || v.data[i]>=127) return NULL;
    return (const char *)v.data;
}
static uint8_t *
p1_sf_out(struct p1_sfiles *s,unsigned bytes)
{
    unsigned off=s->length;
    if (off>P1_SF_REPLY-4) return NULL;
    unsigned start=bytes?((off+11u)&~7u):(off+4u);
    if (start>P1_SF_REPLY || bytes>P1_SF_REPLY-start) return NULL;
    memset(s->reply+off,0,start-off+bytes);p1_sle(s->reply+off,bytes,4);
    s->length=start+bytes;
    return s->reply+start;
}
static struct p1_sf_file *
p1_sf_fd(struct p1_sfiles *s,unsigned fd)
{
    if (fd) for (unsigned i=0;i<P1_SF_FD;i++) if (s->file[i].fd==fd) return s->file+i;
    return NULL;
}
static struct p1_sf_dir *
p1_sf_directory(struct p1_sfiles *s,uint64_t key)
{
    if (key) for (unsigned i=0;i<P1_SF_DIRS;i++) if (s->dir[i].token==key) return s->dir+i;
    return NULL;
}
static int32_t
p1_sf_ctl(struct p1_sfiles *s,unsigned method,unsigned ni,unsigned no,const struct p1_sf_buf *v)
{
    if (no!=2 || v[0].n!=8 || (method==0?ni!=2:ni!=1)) return P1_SF_BAD;
    unsigned first=p1_s32(v[0].data),len=p1_s32(v[0].data+4);
    if (method>1 || len>P1_SF_MAX) return P1_SF_BAD;
    uint8_t *a=p1_sf_out(s,method?4:8);
    if (!a || !p1_sf_out(s,len)) return P1_SF_SHORT;
    s->control_ops++;
    if (method) return first==1?0:P1_SF_BAD;
    const char *name=p1_sf_string(v[1]);
    if (!name || first!=v[1].n) return P1_SF_BAD;
    if (strcmp(name,"apps_std")) {
        s->unknown_name++;p1_sle(a+4,(uint32_t)-5,4);
        return -5;
    }
    s->interface++;p1_sle(a,1,4);return 0;
}
static int32_t
p1_sf_call(struct p1_sfiles *s,unsigned method,unsigned ni,unsigned no,const struct p1_sf_buf *v)
{
    const uint8_t *arg=v[0].data;
    unsigned n=v[0].n;
    if (method==31 && n>=8 && p1_s32(arg)==31) {arg+=4;n-=4;}
    if (n<4) return P1_SF_BAD;
    uint32_t key=p1_s32(arg);
    struct p1_reg_path path={0};
    uint8_t *out;
    s->methods[method]++;
    switch (method) {
    case 2:case 3:case 4:case 9: {
        if (ni!=1 || no!=(method==4?2u:0u) || n!=(method==4?8u:method==9?12u:4u)) return P1_SF_BAD;
        struct p1_sf_file *file=p1_sf_fd(s,key);
        if (!file || !file->entry) return P1_SF_BAD;
        const struct p1_reg_entry *e=file->entry;
        if (method==2) return 0;
        if (method==3) {*file=(struct p1_sf_file){0};s->closed++;return 0;}
        if (method==9) {
            unsigned whence=p1_s32(arg+8);
            int64_t off=(int32_t)p1_s32(arg+4);
            if (whence>2) return P1_SF_BAD;
            if (whence) off+=whence==1?file->offset:e->size;
            if (off<0 || off>e->size) {s->seek_errors++;return P1_SF_FAIL;}
            file->offset=(unsigned)off;s->seeks++;return 0;
        }
        unsigned want=p1_s32(arg+4);
        if (want>P1_SF_MAX || file->offset>e->size) return P1_SF_SHORT;
        uint8_t *header=p1_sf_out(s,8);
        out=p1_sf_out(s,want);
        if (!header || !out) return P1_SF_SHORT;
        unsigned got=e->size-file->offset;
        if (got>want) got=want;
        if (got) memcpy(out,e->data+file->offset,got);
        p1_sle(header,got,4);p1_sle(header+4,got<want,4);
        file->offset+=got;s->read_bytes+=got;s->reads++;
        return 0;
    }
    case 19: {
        if (ni!=5 || no!=1 || n!=16) return P1_SF_BAD;
        for (unsigned i=1;i<5;i++) if (p1_s32(arg+4*(i-1))!=v[i].n) return P1_SF_BAD;
        const char *env=p1_sf_string(v[1]),*mode=p1_sf_string(v[4]),*name=p1_sf_string(v[3]);
        out=p1_sf_out(s,4);
        if (!env || !mode || !name || !out) return P1_SF_BAD;
        if (strcmp(mode,"r") && strcmp(mode,"rb")) {
            s->denied++;s->denied_write++;
            s->write_group[p1_reg_lookup(name,&path)?path.folder:0]++;
            return P1_SF_UNSUPPORTED;
        }
        if (strcmp(env,"ADSP_LIBRARY_PATH") && strcmp(env,"ADSP_AVS_CFG_PATH")) return P1_SF_BAD;
        if (!p1_reg_lookup(name,&path)) {s->denied++;s->read_denied[method==19?0:method==26?1:2]++;return P1_SF_FAIL;}
        const struct p1_reg_entry *e=p1_reg_find(&s->reg,&path);
        if (!e) {s->missing++;return P1_SF_FAIL;}
        for (unsigned i=0;i<P1_SF_FD;i++) if (!s->file[i].fd) {
            unsigned fd=++s->files;
            s->file[i]=(struct p1_sf_file){fd,0,e};
            s->accessed[e->group]++;p1_sle(out,fd,4);return 0;
        }
        return P1_SF_NOMEM;
    }
    case 26:case 31: {
        if (ni!=2 || n!=4 || key!=v[1].n || (no!=1 && !(method==31 && no==2))) return P1_SF_BAD;
        const char *name=p1_sf_string(v[1]);
        out=p1_sf_out(s,method==26?8:96);
        if (!out || (no==2 && !p1_sf_out(s,8)) || !name) return P1_SF_BAD;
        if (!p1_reg_lookup(name,&path)) {s->denied++;s->read_denied[method==19?0:method==26?1:2]++;return P1_SF_FAIL;}
        if (method==26) {
            if (*path.leaf) return P1_SF_FAIL;
            for (unsigned i=0;i<P1_SF_DIRS;i++) if (!s->dir[i].token) {
                uint64_t token=0x10000ull+(++s->dirs);
                s->dir[i]=(struct p1_sf_dir){token,path.folder,0};
                p1_sle(out,token,8);return 0;
            }
            return P1_SF_NOMEM;
        }
        const struct p1_reg_entry *e=p1_reg_find(&s->reg,&path);
        if (*path.leaf && !e) {s->missing++;return P1_SF_FAIL;}
        p1_sle(out+16,e?(unsigned)(e-s->reg.rows)+1:256u+path.folder,8);
        p1_sle(out+24,e?0100444u:0040555u,4);
        p1_sle(out+28,1,4);p1_sle(out+40,e?e->size:0,8);
        s->stats++;return 0;
    }
    case 27:case 28: {
        if (ni!=1 || n!=8 || no!=(method==28)) return P1_SF_BAD;
        struct p1_sf_dir *d=p1_sf_directory(s,p1_s64(arg));
        if (!d) return P1_SF_BAD;
        if (method==27) {*d=(struct p1_sf_dir){0};s->dir_closed++;return 0;}
        out=p1_sf_out(s,264);
        if (!out) return P1_SF_SHORT;
        while (d->at<s->reg.count) {
            const struct p1_reg_entry *e=s->reg.rows+d->at++;
            if (e->group!=d->group) continue;
            size_t len=strlen(e->name);
            if (len>=256) return P1_SF_BAD;
            memcpy(out+4,e->name,len+1);
            s->entries++;return 0;
        }
        p1_sle(out+260,1,4);return 0;
    }
    default:return P1_SF_UNSUPPORTED;
    }
}
static int32_t
p1_sf_serve(struct p1_sfiles *s,uint32_t handle,uint32_t sc,const uint8_t *data,unsigned bytes)
{
    struct p1_sf_buf part[5]={0};
    unsigned method=(sc>>24)&31,ni=(sc>>16)&255,no=(sc>>8)&255;
    int32_t rc=P1_SF_BAD;
    s->length=0;
    if (s->requests>=P1_SF_LIMIT) return P1_SF_SHORT;
    s->requests++;
    if (!(sc&0xe00000ffu) && p1_sf_decode(part,ni,no,data,bytes)) {
        if (!handle) rc=p1_sf_ctl(s,method,ni,no,part);
        else if (handle==1 && s->interface) rc=p1_sf_call(s,method,ni,no,part);
        else rc=P1_SF_UNSUPPORTED;
    }
    if (!rc) s->success++;
    else {
        if (rc==P1_SF_BAD || rc==P1_SF_SHORT) s->malformed++;
        else if (rc==P1_SF_UNSUPPORTED || rc==-5) s->unsupported++;
        else s->failed++;
        if (!s->first_error) {
            s->first_error=(uint32_t)rc;s->first_handle=handle;s->first_method=method;
            s->first_nin=ni;s->first_nout=no;s->first_size=bytes;
        }
        if (!s->length && no<=2) for (unsigned i=0;i<no;i++) (void)p1_sf_out(s,0);
    }
    return rc;
}
#endif
