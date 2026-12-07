#ifndef _PARSER_
#define _PARSER_
#include <core.p4>
#include <tna.p4>
#include "header.p4"
#include "util.p4"

parser SwitchIngressParser(
        packet_in pkt,
        out header_t hdr,
        out metadata_t ig_md,
        out ingress_intrinsic_metadata_t ig_intr_md) {
    TofinoIngressParser() tofino_parser;

    state start {
        tofino_parser.apply(pkt, ig_intr_md);
        ig_md.port_ip = 32w0;
        ig_md.port_mac = 48w0;
        ig_md.egress_port = 9w0;
        ig_md.checksum_upd_ipv4 = 1w0;
        transition parse_ethernet;
    }

    state parse_ethernet {
        pkt.extract(hdr.ethernet);
        transition select(hdr.ethernet.ether_type) {
            ETHERTYPE_IPV4 : parse_ipv4;
            ETHERTYPE_ARP : parse_arp;
            default: accept;
        }
    }

    state parse_arp {
        pkt.extract(hdr.arp);
        transition accept;
    }

    state parse_ipv4 {
        pkt.extract(hdr.ipv4);
        transition select(hdr.ipv4.protocol) {
            IP_PROTOCOLS_UDP : parse_udp;
            IP_PROTOCOLS_ICMP : parse_icmp;
            IP_PROTOCOLS_TCP : parse_tcp;
            default: accept;
        }
    }

    state parse_icmp {
        pkt.extract(hdr.icmp);
        transition accept;
    }
    state parse_udp{
        pkt.extract(hdr.udp);
        transition select(hdr.udp.src_port, hdr.udp.dst_port) {
            (HPCC_UDP_PORT, _): parse_hpcc;
            (_, HPCC_UDP_PORT): parse_hpcc;
            default: accept;
        }
    }

    state parse_hpcc {
        pkt.extract(hdr.hpcc);
        transition select(hdr.hpcc.magic[31:16]) {
            16w0x4850: parse_hpcc_int;
            default: accept;
        }
    }

    state parse_hpcc_int {
        pkt.extract(hdr.hpcc_int);
        transition accept;
    }
    state parse_tcp{
        pkt.extract(hdr.tcp);
        transition accept;
    }
}

parser SimpleIngressParser(
        packet_in pkt,
        out header_t hdr,
        out metadata_t ig_md,
        out ingress_intrinsic_metadata_t ig_intr_md) {

    TofinoIngressParser() tofino_parser;
    state start {
        tofino_parser.apply(pkt, ig_intr_md);
        transition accept;
    }
}

control SwitchIngressDeparser(
        packet_out pkt,
        inout header_t hdr,
        in metadata_t ig_md,
        in ingress_intrinsic_metadata_for_deparser_t ig_dprsr_md) {

    Checksum() ipv4_checksum;

    apply {
        /* TTL 被修改后重新计算 IPv4 头校验和 */
        if (ig_md.checksum_upd_ipv4 == 1) {
            hdr.ipv4.checksum = ipv4_checksum.update({
                hdr.ipv4.version,
                hdr.ipv4.ihl,
                hdr.ipv4.diffserv,
                hdr.ipv4.total_len,
                hdr.ipv4.identification,
                hdr.ipv4.flags,
                hdr.ipv4.frag_offset,
                hdr.ipv4.ttl,
                hdr.ipv4.protocol,
                hdr.ipv4.src_ip,
                hdr.ipv4.dst_ip});
        }
        pkt.emit(hdr);
    }
}
parser SwitchEgressParser(
        packet_in pkt,
        out header_t hdr,
        out egress_metadata_t eg_md,
        out egress_intrinsic_metadata_t eg_intr_md){

    TofinoEgressParser() tofino_parser;

    state start {
        tofino_parser.apply(pkt, eg_intr_md);
        eg_md.port_ip = 32w0;
        eg_md.port_mac = 48w0;
        eg_md.ecn_threshold_met = 1w0;
        eg_md.checksum_upd_ipv4 = 1w0;
        eg_md.hpcc_capacity_bytes_per_sec = 64w0;
        transition parse_ethernet;
    }

    state parse_ethernet {
        pkt.extract(hdr.ethernet);
        transition select(hdr.ethernet.ether_type) {
            ETHERTYPE_IPV4 : parse_ipv4;
            ETHERTYPE_ARP : parse_arp;
            default: accept;
        }
    }

    state parse_arp {
        pkt.extract(hdr.arp);
        transition accept;
    }

    state parse_ipv4 {
        pkt.extract(hdr.ipv4);
        transition select(hdr.ipv4.protocol) {
            IP_PROTOCOLS_UDP : parse_udp;
            IP_PROTOCOLS_ICMP : parse_icmp;
            IP_PROTOCOLS_TCP : parse_tcp;
            default: accept;
        }
    }

    state parse_icmp {
        pkt.extract(hdr.icmp);
        transition accept;
    }
    state parse_udp{
        pkt.extract(hdr.udp);
        transition select(hdr.udp.src_port, hdr.udp.dst_port) {
            (HPCC_UDP_PORT, _): parse_hpcc;
            (_, HPCC_UDP_PORT): parse_hpcc;
            default: accept;
        }
    }

    state parse_hpcc {
        pkt.extract(hdr.hpcc);
        transition select(hdr.hpcc.magic[31:16]) {
            16w0x4850: parse_hpcc_int;
            default: accept;
        }
    }

    state parse_hpcc_int {
        pkt.extract(hdr.hpcc_int);
        transition accept;
    }
    state parse_tcp{
        pkt.extract(hdr.tcp);
        transition accept;
    }
}

control SwitchEgressDeparser(
        packet_out pkt,
        inout header_t hdr,
        in egress_metadata_t eg_md,
        in egress_intrinsic_metadata_for_deparser_t eg_intr_dprsr_md) {

    Checksum() ipv4_checksum;
    Checksum() hpcc_int_checksum;

    apply {
        if (eg_md.checksum_upd_ipv4 == 1) {
            hdr.ipv4.checksum = ipv4_checksum.update({
                hdr.ipv4.version,
                hdr.ipv4.ihl,
                hdr.ipv4.diffserv,
                hdr.ipv4.total_len,
                hdr.ipv4.identification,
                hdr.ipv4.flags,
                hdr.ipv4.frag_offset,
                hdr.ipv4.ttl,
                hdr.ipv4.protocol,
                hdr.ipv4.src_ip,
                hdr.ipv4.dst_ip});
        }
        if (eg_md.hpcc_checksum_update == 1) {
            hdr.hpcc_int.checksum_compensation = hpcc_int_checksum.update({
                hdr.hpcc_int.switch_id,
                hdr.hpcc_int.egress_port,
                hdr.hpcc_int.queue_id,
                hdr.hpcc_int.flags,
                hdr.hpcc_int.queue_cells,
                hdr.hpcc_int.tx_bytes,
                hdr.hpcc_int.timestamp_ns,
                hdr.hpcc_int.capacity_bytes_per_sec,
                hdr.hpcc_int.reserved});
        }
        pkt.emit(hdr);
    }
}

#endif /* _PARSER_ */
