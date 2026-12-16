#include <core.p4>
#include <tna.p4>
// 同一目的端固定经过两次 TM。68 的队列 0/1 指向 H1/H2，196 的队列 0 指向 H3。
const PortId_t FWD = 9w196;
const PortId_t REV = 9w68;
const bit<32> H1 = 0xc0a80102;
const bit<32> H2 = 0xc0a80202;
const bit<32> H3 = 0xc0a80302;

header arp_t {
    bit<16> hw; bit<16> pr; bit<8> hlen; bit<8> plen; bit<16> op;
    bit<48> smac; bit<32> sip; bit<48> dmac; bit<32> dip;
}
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
// 每槽 24 B。保留 32 位计数、48 位时钟和 19 位队列深度的全部有效位。
header int_t {
    bit<8> hop; bit<8> qid; bit<16> port; bit<8> valid; bit<24> depth;
    bit<32> tx; bit<48> ts; bit<32> cap; bit<16> comp;
}
struct H { eth_t eth; arp_t arp; ip_t ip; udp_t udp; base_t hp; int_t a; int_t b; }
struct M { bit<9> idx; bit<32> cap; bit<1> congested; }
parser Ip(packet_in p, out H h, out M m, out ingress_intrinsic_metadata_t ig) {
    state start {
        p.extract(ig); m.idx=0; m.cap=0; m.congested=0;
        transition select(ig.resubmit_flag) { 0: normal; default: reject; }
    }
    state normal {
        p.advance(PORT_METADATA_SIZE); p.extract(h.eth);
        transition select(h.eth.kind) { 0x0800: ipv4; 0x0806: arp; 0x88b5: accept; default: reject; }
    }
    state arp { p.extract(h.arp); transition accept; }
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
    // 只有前面板入口可以执行第一遍。回流口只能执行最后一遍，未命中即丢弃。
    action first(PortId_t loop, QueueId_t q) {
        tm.qid=q;
        tm.ucast_egress_port=loop;
        h.ip.ttl=h.ip.ttl-1;
    }
    action last(PortId_t port, bit<48> router, bit<48> peer) {
        tm.qid=0;
        tm.ucast_egress_port=port;
        h.eth.src=router; h.eth.dst=peer;
        h.ip.ttl=h.ip.ttl-1;
    }
    table paths {
        key = { ig.ingress_port: exact; h.ip.src: exact; h.ip.dst: exact; }
        actions = { first; last; drop; }
        const default_action = drop();
        size = 32;
        const entries = {
            (133,H2,H1): first(68,0);
            (68,H2,H1): last(132,0x8c1f64691f01,0x020000000001);
            (134,H3,H1): first(68,0);
            (68,H3,H1): last(132,0x8c1f64691f01,0x020000000001);
            (132,H1,H2): first(68,1);
            (68,H1,H2): last(133,0x8c1f64691f02,0x020000000002);
            (134,H3,H2): first(68,1);
            (68,H3,H2): last(133,0x8c1f64691f02,0x020000000002);
            (132,H1,H3): first(196,0);
            (196,H1,H3): last(134,0x8c1f64691f03,0x020000000003);
            (133,H2,H3): first(196,0);
            (196,H2,H3): last(134,0x8c1f64691f03,0x020000000003);
        }
    }
    // 独立实验协调帧仅在 101 的 CPU 口和这三个主机之间传递。
    action direct(PortId_t dst) { tm.ucast_egress_port=dst; }
    table lab_control {
        key = { ig.ingress_port: exact; h.eth.src: exact; h.eth.dst: exact; }
        actions = { direct; drop; }
        const default_action=drop();
        size=8;
        const entries = {
            (64,0x0090fb7d6041,0x020000000001): direct(132);
            (64,0x0090fb7d6041,0x020000000002): direct(133);
            (64,0x0090fb7d6041,0x020000000003): direct(134);
            (132,0x020000000001,0x0090fb7d6041): direct(64);
            (133,0x020000000002,0x0090fb7d6041): direct(64);
            (134,0x020000000003,0x0090fb7d6041): direct(64);
        }
    }
    action reply(bit<48> mac) {
        bit<32> tmp=h.arp.sip;
        tm.ucast_egress_port=ig.ingress_port;
        h.eth.dst=h.arp.smac; h.eth.src=mac;
        h.arp.op=2; h.arp.dmac=h.arp.smac;
        h.arp.sip=h.arp.dip; h.arp.dip=tmp;
        h.arp.smac=mac;
    }
    table local_arp {
        key = { ig.ingress_port: exact; h.arp.dip: exact;
                h.arp.op: exact; h.arp.hw: exact; h.arp.pr: exact;
                h.arp.hlen: exact; h.arp.plen: exact; }
        actions = { reply; drop; }
        const default_action = drop();
        size = 8;
        const entries = {
            (132,0xc0a80101,1,1,0x0800,6,4): reply(0x8c1f64691f01);
            (133,0xc0a80201,1,1,0x0800,6,4): reply(0x8c1f64691f02);
            (134,0xc0a80301,1,1,0x0800,6,4): reply(0x8c1f64691f03);
        }
    }
    apply {
        if (parser_md.parser_err != 0) { drop(); }
        else if (h.eth.kind == 0x88b5) { lab_control.apply(); }
        else if (h.arp.isValid()) {
            local_arp.apply();
        } else if (h.ip.isValid() && h.ip.ttl>1) { paths.apply(); }
        else { drop(); }
    }
}
control Id(packet_out p, inout H h, in M m,
           in ingress_intrinsic_metadata_for_deparser_t dep) {
    apply { p.emit(h); }
}
parser Ep(packet_in p, out H h, out M m, out egress_intrinsic_metadata_t eg) {
    state start {
        p.extract(eg); m.idx=0; m.cap=0; m.congested=0; p.extract(h.eth);
        transition select(h.eth.kind) { 0x0800: ipv4; 0x0806: accept; 0x88b5: accept; default: reject; }
    }
    state ipv4 {
        p.extract(h.ip);
        transition select(h.ip.proto) { 1: accept; 6: accept; 17: udp; default: reject; }
    }
    state udp {
        p.extract(h.udp);
        transition select(h.udp.dst,h.udp.len) {
            (50000,1292): data_path;
            (50000,92): ack_path;
            default: accept;
        }
    }
    state data_path {
        p.extract(h.hp);
        transition select(h.hp.ver,h.hp.kind) { (3,1): slots; default: reject; }
    }
    state ack_path {
        p.extract(h.hp);
        transition select(h.hp.ver,h.hp.kind) { (3,2): accept; default: reject; }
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
    action set_cap(bit<32> capacity_Bps) { m.cap=capacity_Bps; }
    table capacities {
        key = { m.idx: exact; }
        actions = { set_cap; }
        size = 16;
        default_action = set_cap(0);
    }
    apply {
        bit<32> tx;
        // 寄存器 500 对应 dev_port 68 的物理队列 1。控制帧不进入工作负载计数。
        m.idx=eg.egress_port;
        if (eg.egress_port==REV && eg.egress_qid==1) { m.idx=9w500; }
        if (h.eth.kind==0x88b5) { m.idx=9w501; }
        tx=count_bytes.execute(m.idx);
        capacities.apply();
        // 以入队深度 820 cells 作为 CE 门限，分段比较高位。
        if (eg.enq_qdepth[18:10]!=0) { m.congested=1; }
        if (eg.enq_qdepth[9:2]>=205) { m.congested=1; }
        if (parser_md.parser_err!=0) { dep.drop_ctl=1; }
        else if (!h.ip.isValid()) { /* ARP 不做标记。 */ }
        else if (h.ip.proto==6) {
            if (m.congested==1 && h.ip.ecn!=0) { h.ip.ecn=3; }
        } else if (!h.hp.isValid()) { /* ICMP 和普通 UDP。 */ }
        else if (h.hp.magic!=0x48504343) { dep.drop_ctl=1; }
        else if (h.a.isValid()) {
            if (eg.egress_port==FWD || eg.egress_port==REV) {
                h.a.hop=1; h.a.port=(bit<16>)eg.egress_port;
                h.a.qid=(bit<8>)eg.egress_qid; h.a.valid=1;
                h.a.depth=(bit<24>)eg.enq_qdepth; h.a.tx=tx;
                h.a.ts=(bit<48>)parser_md.global_tstamp; h.a.cap=m.cap;
            } else if (h.a.hop==1 && h.a.valid==1) {
                h.b.hop=2; h.b.port=(bit<16>)eg.egress_port;
                h.b.qid=(bit<8>)eg.egress_qid; h.b.valid=1;
                h.b.depth=(bit<24>)eg.enq_qdepth; h.b.tx=tx;
                h.b.ts=(bit<48>)parser_md.global_tstamp; h.b.cap=m.cap;
            } else { dep.drop_ctl=1; }
        }
    }
}
control Ed(packet_out p, inout H h, in M m,
           in egress_intrinsic_metadata_for_deparser_t dep) {
    // 每个 24 字节槽各自反码求和为 0xffff，更新 INT 后 UDP 校验和仍有效。
    Checksum() ip_sum; Checksum() slot1; Checksum() slot2;
    apply {
        if (h.ip.isValid()) { h.ip.sum=ip_sum.update({h.ip.vi,h.ip.dscp,h.ip.ecn,h.ip.len,h.ip.id,
            h.ip.frag,h.ip.ttl,h.ip.proto,h.ip.src,h.ip.dst}); }
        if(h.a.isValid()) {
            h.a.comp=slot1.update({h.a.hop,h.a.qid,h.a.port,h.a.valid,h.a.depth,
                                h.a.tx,h.a.ts,h.a.cap});
            h.b.comp=slot2.update({h.b.hop,h.b.qid,h.b.port,h.b.valid,h.b.depth,
                                h.b.tx,h.b.ts,h.b.cap});
        }
        p.emit(h);
    }
}
Pipeline(Ip(),Ig(),Id(),Ep(),Eg(),Ed()) pipe;
Switch(pipe) main;
