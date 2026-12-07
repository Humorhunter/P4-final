#ifndef _HEADER_
#define _HEADER_

typedef bit<48> mac_addr_t;
typedef bit<16> ether_type_t;
typedef bit<8> ip_protocol_t;
typedef bit<32> ipv4_addr_t;
typedef bit<9>   portid_t;
const bit<10> ECN_MARK_THRESHOLD_LOW_CELLS = 10w820;
const bit<16> HPCC_UDP_PORT = 16w50000;
const bit<32> HPCC_MAGIC = 32w0x48504343;
const bit<8> HPCC_VERSION = 8w1;
const bit<8> HPCC_TYPE_DATA = 8w1;
const bit<8> HPCC_TYPE_ACK = 8w2;
const ether_type_t ETHERTYPE_IPV4 = 16w0x0800;
const ether_type_t ETHERTYPE_ARP = 16w0x0806;
const ether_type_t ETHERTYPE_UPLOAD = 16w0x0866;

const ip_protocol_t IP_PROTOCOLS_ICMP = 1;
const ip_protocol_t IP_PROTOCOLS_TCP = 6;
const ip_protocol_t IP_PROTOCOLS_UDP = 17;

const bit<16> ARP_OPCODE_REQUEST = 16w1;
const bit<16> ARP_OPCODE_REPLY = 16w2;


header ethernet_h {
    mac_addr_t dst_mac;
    mac_addr_t src_mac;
    ether_type_t ether_type;
}

header ipv4_h {
    bit<4> version;
    bit<4> ihl;
    bit<8> diffserv;
    bit<16> total_len;
    bit<16> identification;
    bit<3> flags;
    bit<13> frag_offset;
    bit<8> ttl;
    bit<8> protocol;
    bit<16> checksum;
    ipv4_addr_t src_ip;
    ipv4_addr_t dst_ip;
}
header icmp_h {
    bit<8>  type;
    bit<8>  code;
    bit<16> checksum;
    bit<16> id;
    bit<16> seq_no;
    // bit<64> tstamp;
}
header arp_h {
    bit<16> hw_type;
    bit<16> proto_type;
    bit<8> hw_addr_len;
    bit<8> proto_addr_len;
    bit<16> opcode;
    mac_addr_t sender_mac;
    ipv4_addr_t sender_ip;
    mac_addr_t target_mac;
    ipv4_addr_t target_ip;
    // ...
}

header udp_h {
    bit<16> src_port;
    bit<16> dst_port;
    bit<16> hdr_length;
    bit<16> checksum;
}

header hpcc_h {
    bit<32> magic;
    bit<8> version;
    bit<8> packet_type;
    bit<16> flags;
    bit<64> flow_id;
    bit<64> seq_no;
    bit<64> ack_no;
    bit<16> data_len;
    bit<16> reserved;
}

header hpcc_int_h {
    bit<16> switch_id;
    bit<16> egress_port;
    bit<16> queue_id;
    bit<16> flags;
    bit<32> queue_cells;
    bit<64> tx_bytes;
    bit<64> timestamp_ns;
    bit<64> capacity_bytes_per_sec;
    bit<16> checksum_compensation;
    bit<16> reserved;
}

header tcp_h {
    bit<16> src_port;
    bit<16> dst_port;
    bit<32> seq_no;
    bit<32> ack_no;
    bit<4> data_offset;
    bit<4> res;
    bit<8> flags;
    bit<16> window;
    bit<16> checksum;
    bit<16> urgent_ptr;
}

header upload_h {
    mac_addr_t arp_mac;
    ipv4_addr_t src_ip;
    ipv4_addr_t dst_ip;
}

struct header_t {
    ethernet_h ethernet;
    ipv4_h ipv4;
    arp_h arp;
    tcp_h tcp;
    udp_h udp;
    hpcc_h hpcc;
    hpcc_int_h hpcc_int;
    icmp_h     icmp;
    // Add more headers here.
    upload_h upload;
}

struct metadata_t {
    ipv4_addr_t port_ip;
    mac_addr_t port_mac;
    portid_t    egress_port;
    bit<1>      checksum_upd_ipv4;
    // Add metadata fields here.
}
struct egress_metadata_t{
    ipv4_addr_t port_ip;
    mac_addr_t port_mac;
    bit<1> ecn_threshold_met;
    bit<1> checksum_upd_ipv4;
    bit<1> hpcc_checksum_update;
    bit<64> hpcc_capacity_bytes_per_sec;
}
struct empty_header_t {}

struct empty_metadata_t {}



#endif /* _HEADER_ */
