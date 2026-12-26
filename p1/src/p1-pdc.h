/* Read-only PDC wire codec. The only request kinds are Selected, List and
 * Info. IDs never leave the bounded buffers, and are not printable strings.
 * Sources and DSDS addendum: p1/scripts/pdc_refs.py. */
#ifndef P1_PDC_H
#define P1_PDC_H
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include <string.h>
enum { P1_PDC_SELECTED=0x22, P1_PDC_LIST=0x24, P1_PDC_INFO=0x28 };
struct p1_pdc_id { uint8_t length,bytes[255]; };
struct p1_pdc_result {
    struct p1_pdc_id active,pending;
    uint32_t version,size;
    uint8_t count,listed,listed_pending;
    bool has_count,has_version,has_size;
};
struct p1_pdc_tx {
    uint16_t transaction,message,error,ind_error;
    uint32_t token;
    int8_t sub;
    uint8_t kind;
    bool response,indication;
    struct p1_pdc_result result;
};
static uint16_t p1_pd16(const uint8_t *p){return p[0]|(uint16_t)p[1]<<8;}
static uint32_t p1_pd32(const uint8_t *p){return p1_pd16(p)|(uint32_t)p1_pd16(p+2)<<16;}
static void p1_pdword(uint8_t *p,uint32_t x){
    for(unsigned i=0;i<4;i++)p[i]=(uint8_t)(x>>(8*i));
}
static void p1_pdtlv(uint8_t *p,uint8_t tag,uint32_t value){
    p[0]=tag;p[1]=4;p[2]=0;p1_pdword(p+3,value);
}
static bool p1_pdmatch(const struct p1_pdc_id *a,const uint8_t *b,size_t n){
    return n && n==a->length && !memcmp(a->bytes,b,n);
}
static size_t p1_pdc_encode(const struct p1_pdc_tx *q,const struct p1_pdc_id *id,uint8_t *p,size_t n){
    if(!q || !p || !q->transaction || !q->token || q->kind>1 ||
       (q->message!=P1_PDC_SELECTED && q->message!=P1_PDC_LIST && q->message!=P1_PDC_INFO) ||
       q->sub < -1 || q->sub>1 || (q->sub>=0 && (!q->kind || q->message!=P1_PDC_SELECTED)) ||
       ((q->message==P1_PDC_INFO)!=(id!=NULL)) || (id && !id->length))return 0;
    size_t len=21+(q->sub>=0?7:0)+(id?1+id->length:0);
    if(len>n)return 0;
    p[0]=0;p[1]=q->transaction;p[2]=q->transaction>>8;p[3]=q->message;p[4]=0;
    p[5]=(uint8_t)(len-7);p[6]=(uint8_t)((len-7)>>8);
    if(q->message==P1_PDC_LIST){
        p1_pdtlv(p+7,0x10,q->token);p1_pdtlv(p+14,0x11,q->kind);
    }else{
        p1_pdtlv(p+7,1,q->kind);
        size_t at=14;
        if(id){
            p[8]=(uint8_t)(5+id->length);p[9]=(5+id->length)>>8;
            p[14]=id->length;memcpy(p+15,id->bytes,id->length);at+=1+id->length;
        }
        p1_pdtlv(p+at,0x10,q->token);
        if(q->sub>=0)p1_pdtlv(p+at+7,0x11,(uint32_t)q->sub);
    }
    return len;
}
static bool p1_pdlist(struct p1_pdc_result *v,const uint8_t *p,size_t n,uint8_t kind,
                      const struct p1_pdc_id ids[4],const struct p1_pdc_id pending[4]){
    if(!n || !ids)return false;
    size_t at=1;v->count=p[0];v->has_count=true;
    for(unsigned i=0;i<v->count;i++){
        if(n-at<5 || p1_pd32(p+at)!=kind)return false;
        size_t len=p[at+4];at+=5;if(!len || len>n-at)return false;
        for(unsigned j=kind?1:0;j<(kind?4:1);j++){
            if(p1_pdmatch(ids+j,p+at,len))v->listed|=(uint8_t)(1u<<j);
            if(pending && p1_pdmatch(pending+j,p+at,len))v->listed_pending|=(uint8_t)(1u<<j);
        }
        at+=len;
    }
    return at==n;
}
/* Return 1 for a new matching half, 0 for unrelated/duplicate traffic,
 * -1 for invalid messages. Indication transaction IDs are server-generated.
 * Both halves must arrive, in either order, before publishing any IDs. */
static int p1_pdc_decode_both(struct p1_pdc_tx *q,const uint8_t *p,size_t n,const struct p1_pdc_id ids[4],
                              const struct p1_pdc_id pending[4]){
    if(!p || !q || n<7 || !q->transaction || !q->token)return -1;
    if(p1_pd16(p+3)!=q->message || (p[0]!=2 && p[0]!=4))return 0;
    bool ind=p[0]==4;
    if((ind && q->indication) || (!ind && (q->response || p1_pd16(p+1)!=q->transaction)))return 0;
    if(p1_pd16(p+5)!=n-7)return -1;
    struct p1_pdc_result v={0};uint8_t seen[32]={0};
    bool token=false,result=false;uint16_t error=0;
    for(size_t at=7;at<n;){
        if(n-at<3)return -1;
        uint8_t tag=p[at];size_t len=p1_pd16(p+at+1);at+=3;
        if(len>n-at || (seen[tag/8]&(1u<<(tag%8))))return -1;
        seen[tag/8]|=(uint8_t)(1u<<(tag%8));
        const uint8_t *b=p+at;at+=len;
        if(tag==0x10){
            if(len!=4)return -1;
            if(p1_pd32(b)!=q->token)return 0;
            token=true;
        }else if(!ind && tag==2){
            if(len!=4 || p1_pd16(b)>1)return -1;
            result=true;error=p1_pd16(b+2);
            if((p1_pd16(b)==0)!=(error==0))return -1;
        }else if(ind && tag==1){
            if(len!=2)return -1;
            result=true;error=p1_pd16(b);
        }else if(tag<0x10)return -1;
        else if(ind && q->message==P1_PDC_SELECTED && (tag==0x11 || tag==0x12)){
            if(!len || b[0]+1u!=len)return -1;
            struct p1_pdc_id *dst=tag==0x11?&v.active:&v.pending;
            dst->length=b[0];memcpy(dst->bytes,b+1,b[0]);
        }else if(ind && q->message==P1_PDC_LIST && tag==0x11){
            if(!p1_pdlist(&v,b,len,q->kind,ids,pending))return -1;
        }else if(ind && q->message==P1_PDC_INFO){
            if(tag==0x11){if(len!=4)return -1;v.size=p1_pd32(b);v.has_size=true;}
            if(tag==0x12 && (!len || b[0]+1u!=len))return -1;
            if(tag==0x13){if(len!=4)return -1;v.version=p1_pd32(b);v.has_version=true;}
        }
    }
    if(!result || (ind && !token))return -1;
    if(ind){q->indication=true;q->ind_error=error;if(!error)q->result=v;}
    else{q->response=true;q->error=error;}
    return 1;
}
static int p1_pdc_decode(struct p1_pdc_tx *q,const uint8_t *p,size_t n,const struct p1_pdc_id ids[4]){
    return p1_pdc_decode_both(q,p,n,ids,NULL);
}
static bool p1_pdc_ok(const struct p1_pdc_tx *q){
    return q->response && q->indication && !q->error && !q->ind_error;
}
#endif
