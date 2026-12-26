/* No allocations or retained frame data. Each frame contributes to at most
 * one bucket. Only Ethernet-II and unfragmented IP with plain TCP/UDP are
 * counted. An ARP reply is not proof that a particular gateway answered. */
#ifndef P1_PACKET_H
#define P1_PACKET_H
enum p1_packet_kind { P1_OTHER, P1_ARP_REQUEST, P1_ARP_REPLY, P1_DHCP, P1_DNS,
    P1_HTTPS_SYN, P1_HTTPS_SYNACK, P1_HTTPS_RST, P1_HTTPS_DATA, P1_QUIC_PORT,
    P1_ICMP_ERROR, P1_NDP, P1_PACKET_KINDS };
static inline unsigned p1_u16(const uint8_t *b) { return (unsigned)b[0]*256u+b[1]; }
static inline enum p1_packet_kind
p1_packet_class(const uint8_t *f,size_t have,size_t whole)
{
    if(have<14 || have>whole)return P1_OTHER;
    const uint8_t *ip=f+14;
    unsigned ether=p1_u16(f+12),proto,header,total;
    if(ether==0x0806) {
        if(have<42 || p1_u16(ip)!=1 || p1_u16(ip+2)!=0x0800 || ip[4]!=6 || ip[5]!=4)return P1_OTHER;
        return p1_u16(ip+6)==1?P1_ARP_REQUEST:p1_u16(ip+6)==2?P1_ARP_REPLY:P1_OTHER;
    }
    if(ether==0x0800) {
        if(have<34 || ip[0]>>4!=4 || (p1_u16(ip+6)&0x3fffu))return P1_OTHER;
        header=(ip[0]&15u)*4u;
        if(header<20)return P1_OTHER;
        proto=ip[9];total=p1_u16(ip+2);
    } else if(ether==0x86dd) {
        if(have<54 || ip[0]>>4!=6)return P1_OTHER;
        header=40;proto=ip[6];total=header+p1_u16(ip+4);
    } else return P1_OTHER;
    if(total>whole-14 || total<header+8 || have<14+header+8)return P1_OTHER;
    const uint8_t *p=ip+header;
    unsigned size=total-header;
    if(proto==1 && ether==0x0800 && (p[0]==3 || p[0]==11 || p[0]==12))return P1_ICMP_ERROR;
    if(proto==58 && ether==0x86dd) {
        if(p[0]>=1 && p[0]<=4)return P1_ICMP_ERROR;
        if(p[0]>=133 && p[0]<=136)return P1_NDP;
        return P1_OTHER;
    }
    unsigned src=p1_u16(p),dst=p1_u16(p+2);
    if(proto==17) {
        if(p1_u16(p+4)!=size)return P1_OTHER;
        if(ether==0x0800 && ((src==67 && dst==68)||(src==68 && dst==67)))return P1_DHCP;
        if((src==53 || dst==53) && size>=20)return P1_DNS;
        if(src==443 || dst==443)return P1_QUIC_PORT;
    } else if(proto==6 && size>=20 && have>=14+header+20) {
        unsigned data=(p[12]>>4)*4u,flags=p[13];
        if(data<20 || data>size || (src!=443 && dst!=443))return P1_OTHER;
        if(flags&4)return P1_HTTPS_RST;
        if(flags&2)return flags&16?P1_HTTPS_SYNACK:P1_HTTPS_SYN;
        if(size>data)return P1_HTTPS_DATA;
    }
    return P1_OTHER;
}
#endif
