/* MiCode raphael adsprpc.c get_args, fastrpc_invoke_send, INIT_ATTACH_SENSORS.
 * The single caller owns an isolated bidirectional packet. Do not put host
 * pointers in the remote argument array, the message or the reply cookie. */
#ifndef P1_SRPC_WIRE_H
#define P1_SRPC_WIRE_H
#include "p1-srpc-layout.h"
#include "p1-ssc-wire.h"
#define P1_RPC_SC(method,in,out) (((method)<<24)|((in)<<16)|((out)<<8))
#define P1_RPC_PID 0x4001u /* local client number used by the fixed Vayu listener */
#define P1_RPC_TID 1u
#define P1_RPC_PD 2u
#define P1_RPC_NARG 4u
#define P1_RPC_PAGE 4096u
#define P1_RPC_NOTIFY 0xabcdabcdull
struct p1_rpc_arg {void *ptr; unsigned bytes;};
struct p1_rpc_plan {
    uint8_t message[40];
    uint64_t tag;
    unsigned offset[P1_RPC_NARG],bytes[P1_RPC_NARG],span,nin,count;
};
static bool
p1_rpc_encode(struct p1_rpc_plan *plan,uint8_t *buf,uint32_t seq,uint32_t handle,
    uint32_t sc,const struct p1_rpc_arg *a,bool attach)
{
    unsigned nin=(sc>>16)&255,n=nin+((sc>>8)&255);
    unsigned size=40*n+16*8+64*4;
    if (!plan || !buf || !seq || n>P1_RPC_NARG || (n && !a) || (sc&0xe00000ffu) ||
        (attach && (handle!=1 || sc!=P1_RPC_SC(0,1,0) || a[0].bytes!=4))) return false;
    struct p1_rpc_plan q={.tag=((uint64_t)seq<<12)|0x10u|P1_RPC_PD,.nin=nin,.count=n};
    for (unsigned i=0;i<n;i++) {
        if (!a[i].bytes) continue;
        size=(size+127u)&~127u;
        if (!a[i].ptr || size>P1_SRPC_BYTES || a[i].bytes>P1_SRPC_BYTES-size) return false;
        q.offset[i]=size;q.bytes[i]=a[i].bytes;
        size+=a[i].bytes;
    }
    q.span=(size+4095)&~4095u;
    if (!q.span || q.span>P1_SRPC_BYTES) return false;
    memset(buf,0,q.span);
    for (unsigned i=0;i<n;i++) {
        unsigned off=q.offset[i],len=q.bytes[i];
        p1_sle(buf+16*n+8*i+4,i,4);
        if (!len) continue;
        uint64_t addr=P1_SRPC_IOVA+off;
        p1_sle(buf+16*i,addr,8);
        p1_sle(buf+16*i+8,len,8);
        p1_sle(buf+16*n+8*i,1,4);
        p1_sle(buf+24*n+16*i,addr&~4095ull,8);
        p1_sle(buf+24*n+16*i+8,((off&4095u)+len+4095u)&~4095u,8);
        if (i<nin) memcpy(buf+off,a[i].ptr,len);
    }
    p1_sle(q.message,attach?0:P1_RPC_PID,4);p1_sle(q.message+4,P1_RPC_TID,4);
    p1_sle(q.message+8,q.tag,8);p1_sle(q.message+16,handle,4);
    p1_sle(q.message+20,sc,4);p1_sle(q.message+24,P1_SRPC_IOVA,8);
    p1_sle(q.message+32,q.span,8);
    *plan=q;
    return true;
}
/* All output lengths and addresses must come from the retained AP plan.
 * The remote argument table is never interpreted as memory to dereference. */
static bool
p1_rpc_result(const struct p1_rpc_plan *q,const uint8_t *buf,const struct p1_rpc_arg *a)
{
    if (!q || !buf || q->count>P1_RPC_NARG || q->nin>q->count || (q->count && !a) ||
        !q->span || (q->span&4095) || q->span>P1_SRPC_BYTES) return false;
    for (unsigned i=q->nin;i<q->count;i++) {
        unsigned off=q->offset[i],len=q->bytes[i];
        if (len!=a[i].bytes || (len && (!a[i].ptr || !off || off>q->span || len>q->span-off))) return false;
    }
    for (unsigned i=q->nin;i<q->count;i++)
        if (q->bytes[i]) memcpy(a[i].ptr,buf+q->offset[i],q->bytes[i]);
    return true;
}
struct p1_rpc_mailbox {
    uint64_t tag;
    int32_t status;
    unsigned accepted,foreign,bad,late,notifications;
    bool complete,quarantined;
};
static bool
p1_rpc_arm(struct p1_rpc_mailbox *m,uint64_t tag)
{
    if (!tag || m->tag || m->complete || m->quarantined || m->notifications) return false;
    m->tag=tag;m->status=-1;return true;
}
static void
p1_rpc_deliver(struct p1_rpc_mailbox *m,const uint8_t *p,unsigned n)
{
    if (!p || n!=16) {m->bad++;return;}
    uint64_t tag=p1_s64(p);
    if (tag==P1_RPC_NOTIFY) {m->notifications++;m->quarantined=true;return;}
    if (m->quarantined || !m->tag || m->complete) {m->late++;return;}
    if ((tag&~3ull)!=(m->tag&~3ull) || ((tag&3) && (tag&3)!=P1_RPC_PD)) {m->foreign++;return;}
    m->status=(int32_t)p1_s32(p+8);m->complete=true;m->accepted++;
}
static bool
p1_rpc_consume(struct p1_rpc_mailbox *m,int32_t *status)
{
    if (!m->tag || !m->complete || m->quarantined) return false;
    *status=m->status;m->complete=false;m->tag=0;
    return true;
}
#endif
