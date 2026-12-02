#if __TARGET_TOFINO__ == 3
#include <t3na.p4>
#elif __TARGET_TOFINO__ == 2
#include <t2na.p4>
#else
#include <tna.p4>
#endif

#include "header.p4"
#include "parser.p4"

control SwitchIngress(
        inout header_t hdr,
        inout metadata_t ig_md,
        in ingress_intrinsic_metadata_t ig_intr_md,
        in ingress_intrinsic_metadata_from_parser_t ig_prsr_md,
        inout ingress_intrinsic_metadata_for_deparser_t ig_dprsr_md,
        inout ingress_intrinsic_metadata_for_tm_t ig_tm_md) {

        action ai_drop() {
            ig_dprsr_md.drop_ctl = 0x1; // Drop packet.
        }

        /* 二层转发表：入端口 -> 出端口（用于非网关报文的兜底转发） */
        action ai_forward(portid_t egress_port){
            ig_tm_md.ucast_egress_port = egress_port;
        }

        table ti_forward{
            key = {
                ig_intr_md.ingress_port: exact;
            }
            actions = {
                ai_forward;
                ai_drop;
            }
            size = 1024;
            default_action = ai_drop;
        }

        /* 端口信息表：端口号 -> 该端口对应的网关 IP / MAC */
        action ai_get_port_info(ipv4_addr_t port_ip, mac_addr_t port_mac) {
            ig_md.port_ip = port_ip;
            ig_md.port_mac = port_mac;
        }

        table ti_get_port_info {
            key = {
                ig_md.egress_port: exact;
            }
            actions = {
                ai_get_port_info;
                NoAction;
            }
            size = 64;
            default_action = NoAction;
        }

        /* 三层路由表：目的 IP -> 出端口（最长前缀匹配） */
        action ai_ipv4_forward(portid_t egress_port) {
            ig_tm_md.ucast_egress_port = egress_port;
            ig_md.egress_port = egress_port;
        }

        table ti_ipv4_lpm {
            key = {
                hdr.ipv4.dst_ip: lpm;
            }
            actions = {
                ai_ipv4_forward;
                ai_drop;
            }
            size = 1024;
            default_action = ai_drop;
        }

        /* 下一跳 MAC 缓存表：目的 IP -> 目的 MAC */
        action ai_set_dst_mac(mac_addr_t dst_mac) {
            hdr.ethernet.dst_mac = dst_mac;
        }

        action ai_arp_request() {
            /* 未知下一跳 MAC：上送 CPU，交由控制平面处理 */
            ig_tm_md.ucast_egress_port = (portid_t) 64;
        }

        table ti_set_dst_mac {
            key = {
                hdr.ipv4.dst_ip: exact;
            }
            actions = {
                ai_set_dst_mac;
                ai_arp_request;
                ai_drop;
            }
            size = 1024;
            default_action = ai_drop;
        }

        apply {
            if (hdr.arp.isValid()) {
                /* ARP 报文：用入端口查网关信息 */
                ig_md.egress_port = (portid_t) ig_intr_md.ingress_port;
            } else if (hdr.ipv4.isValid()) {
                /* 三层转发：目的 IP 查路由，出端口写入 ig_md.egress_port */
                ti_ipv4_lpm.apply();
            }

            /* 查端口信息表（ARP 用入端口，IP 转发用出端口） */
            ti_get_port_info.apply();

            if (hdr.arp.isValid()) {
                if (hdr.arp.target_ip == ig_md.port_ip) {
                    if (hdr.arp.opcode == ARP_OPCODE_REQUEST) {
                        /* 代理 ARP：由交换机直接构造 ARP Reply 原路返回 */
                        hdr.arp.opcode = ARP_OPCODE_REPLY;
                        hdr.arp.target_mac = hdr.arp.sender_mac;
                        hdr.arp.target_ip = hdr.arp.sender_ip;
                        hdr.arp.sender_mac = ig_md.port_mac;
                        hdr.arp.sender_ip = ig_md.port_ip;
                        hdr.ethernet.dst_mac = hdr.arp.target_mac;
                        hdr.ethernet.src_mac = hdr.arp.sender_mac;
                        ig_tm_md.ucast_egress_port = ig_intr_md.ingress_port;
                    } else {
                        ti_forward.apply();
                    }
                } else {
                    /* 其它 ARP 报文按二层表转发 */
                    ti_forward.apply();
                }
            } else if (hdr.ipv4.isValid()) {
                /* 改写源 MAC 为出口网关 MAC，目的 MAC 取下一跳主机 MAC */
                hdr.ethernet.src_mac = ig_md.port_mac;
                ti_set_dst_mac.apply();
                hdr.ipv4.ttl = hdr.ipv4.ttl - 1;
                ig_md.checksum_upd_ipv4 = 1;
            } else {
                ti_forward.apply();
            }
        }
}

control SwitchEgress(
    inout header_t hdr,
    inout egress_metadata_t eg_md,
    in egress_intrinsic_metadata_t eg_intr_md,
    in egress_intrinsic_metadata_from_parser_t eg_intr_prsr_md,
    inout egress_intrinsic_metadata_for_deparser_t eg_intr_dprsr_md,
    inout egress_intrinsic_metadata_for_output_port_t eg_intr_oport_md) {
    apply {
        eg_md.ecn_threshold_met = 0;
        eg_md.checksum_upd_ipv4 = 0;
        if (eg_intr_md.enq_qdepth[18:10] != 9w0) {
            eg_md.ecn_threshold_met = 1;
        } else if (eg_intr_md.enq_qdepth[9:0] >= ECN_MARK_THRESHOLD_LOW_CELLS) {
            eg_md.ecn_threshold_met = 1;
        }

        if (hdr.ipv4.isValid() && eg_md.ecn_threshold_met == 1 &&
            (hdr.ipv4.diffserv[1:0] == 2w1 || hdr.ipv4.diffserv[1:0] == 2w2)) {
            hdr.ipv4.diffserv[1:0] = 2w3;
            eg_md.checksum_upd_ipv4 = 1;
        }
    }
}

Pipeline(SwitchIngressParser(),
         SwitchIngress(),
         SwitchIngressDeparser(),
         SwitchEgressParser(),
         SwitchEgress(),
         SwitchEgressDeparser()) pipe;

Switch(pipe) main;
