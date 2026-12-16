#include <core.p4>
#include <tna.p4>
// P4-106, one traversal. P4-101 hpcc_int v1 fills the first slot.

// Static neighbors. Accept only untagged and unfragmented IPv4.
header eth_t { bit<48> dst; bit<48> src; bit<16> kind; }
header ip_t {
    bit<8> vi; bit<6> dscp; bit<2> ecn; bit<16> len; bit<16> id;
    bit<16> frag; bit<8> ttl; bit<8> proto; bit<16> sum;
    bit<32> src; bit<32> dst;
}
header udp_t { bit<16> src; bit<16> dst; bit<16> len; bit<16> sum; }
header base_t {
    bit<32> magic; bit<8> ver; bit<8> kind; bit<16> flags;
    bit<64> flow; bit<64> seq; bit<64> ack; bit<16> len; bit<16> pad;
}
header int_t {
    bit<16> hop; bit<16> port; bit<16> qid; bit<16> valid;
    bit<32> depth; bit<64> tx; bit<64> ts; bit<64> cap;
    bit<16> comp; bit<16> pad;
}
struct H { eth_t eth; ip_t ip; udp_t udp; base_t hp; int_t a; int_t b; }
struct M { bit<64> cap; bit<1> congested; }
parser Ip(packet_in p, out H h, out M m, out ingress_intrinsic_metadata_t ig) {
    state start {
        p.extract(ig); m.cap=0; m.congested=0;
        transition select(ig.resubmit_flag) { 0: normal; default: reject; }
    }
    state normal {
        p.advance(PORT_METADATA_SIZE); p.extract(h.eth);
        transition select(h.eth.kind) { 0x0800: ipv4; default: reject; }
    }
    state ipv4 {
        p.extract(h.ip);
        transition select(h.ip.vi,h.ip.frag[13:0],h.ip.proto) {
            (0x45,0,1): accept;
            (0x45,0,6): accept;
            (0x45,0,17): accept;
            default: reject;
        }
    }
}
control Ig(inout H h, inout M m, in ingress_intrinsic_metadata_t ig,
           in ingress_intrinsic_metadata_from_parser_t parser_md,
           inout ingress_intrinsic_metadata_for_deparser_t dep,
           inout ingress_intrinsic_metadata_for_tm_t tm) {
    action drop() { dep.drop_ctl=1; }
    action route(PortId_t port, bit<48> src_mac, bit<48> dst_mac) {
        tm.ucast_egress_port=port;
        h.eth.src=src_mac;
        h.eth.dst=dst_mac;
        h.ip.ttl=h.ip.ttl-1;
    }
    table links {
        key = { ig.ingress_port: exact; h.ip.src: exact; h.ip.dst: exact; }
        actions = { route; drop; }
        const default_action = drop();
        size = 32;
    }
    apply {
        if (parser_md.parser_err!=0 || h.ip.ttl<2) { drop(); }
        else { links.apply(); }
    }
}
control Id(packet_out p, inout H h, in M m,
           in ingress_intrinsic_metadata_for_deparser_t dep) {
    apply { p.emit(h); }
}
parser Ep(packet_in p, out H h, out M m, out egress_intrinsic_metadata_t eg) {
    state start {
        p.extract(eg); m.cap=0; m.congested=0; p.extract(h.eth); p.extract(h.ip);
        transition select(h.ip.proto) { 1: accept; 6: accept; 17: udp; default: reject; }
    }
    state udp {
        p.extract(h.udp);
        transition select(h.udp.dst,h.udp.len) {
            (50000,1324): data_path;
            (50000,124): ack_path;
            default: reject;
        }
    }
    state data_path {
        p.extract(h.hp);
        transition select(h.hp.ver,h.hp.kind) { (1,1): slots; default: reject; }
    }
    state ack_path {
        p.extract(h.hp);
        transition select(h.hp.ver,h.hp.kind) { (1,2): accept; default: reject; }
    }
    state slots { p.extract(h.a); p.extract(h.b); transition accept; }
}
control Eg(inout H h, inout M m, in egress_intrinsic_metadata_t eg,
           in egress_intrinsic_metadata_from_parser_t parser_md,
           inout egress_intrinsic_metadata_for_deparser_t dep,
           inout egress_intrinsic_metadata_for_output_port_t out_md) {
    Register<bit<32>,bit<9>>(512,32w0) bytes;
    RegisterAction<bit<32>,bit<9>,bit<32>>(bytes) count_bytes = {
        void apply(inout bit<32> value, out bit<32> result) {
            value = value + (bit<32>)eg.pkt_length;
            result = value;
        }
    };
    action set_cap(bit<64> capacity_Bps) { m.cap=capacity_Bps; }
    table capacities {
        key = { eg.egress_port: exact; }
        actions = { set_cap; }
        size = 16;
        default_action = set_cap(0); // Host rejects missing capacity.
    }
    apply {
        bit<32> tx;
        tx=count_bytes.execute((bit<9>)eg.egress_port);
        capacities.apply();
        // 820 = 205 * 4. Match the high 9 bits separately on SDE 9.4.
        if (eg.enq_qdepth[18:10]!=0) { m.congested=1; }
        if (eg.enq_qdepth[9:2]>=205) { m.congested=1; }
        if (parser_md.parser_err!=0) { dep.drop_ctl=1; }
        else if (h.ip.proto==1) { /* ICMP only on configured routes. */ }
        else if (h.ip.proto==6) {
            if (m.congested==1 && h.ip.ecn!=0) { h.ip.ecn=3; }
        } else if (h.hp.magic!=0x48504343) { dep.drop_ctl=1; }
        else if (h.a.isValid()) {
            if (h.a.hop!=1 || h.a.valid!=1) { dep.drop_ctl=1; }
            else if (h.b.hop!=0 || h.b.valid!=0) { dep.drop_ctl=1; }
            else {
                h.b.hop=2; h.b.port=(bit<16>)eg.egress_port;
                h.b.qid=(bit<16>)eg.egress_qid; h.b.valid=1;
                h.b.depth=(bit<32>)eg.enq_qdepth; h.b.tx=(bit<64>)tx;
                h.b.ts=(bit<64>)parser_md.global_tstamp; h.b.cap=m.cap;
            }
        }
    }
}
control Ed(packet_out p, inout H h, in M m,
           in egress_intrinsic_metadata_for_deparser_t dep) {
    Checksum() ip_sum; Checksum() slot2;
    apply {
        h.ip.sum=ip_sum.update({h.ip.vi,h.ip.dscp,h.ip.ecn,h.ip.len,h.ip.id,
            h.ip.frag,h.ip.ttl,h.ip.proto,h.ip.src,h.ip.dst});
        if(h.a.isValid()) {
            h.b.comp=slot2.update({h.b.hop,h.b.port,h.b.qid,h.b.valid,h.b.depth,
                                h.b.tx,h.b.ts,h.b.cap,h.b.pad});
        }
        p.emit(h);
    }
}
Pipeline(Ip(),Ig(),Id(),Ep(),Eg(),Ed()) pipe;
Switch(pipe) main;
