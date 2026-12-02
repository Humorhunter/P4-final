#include <stdio.h>
#include "headers.h"
#include "switch_config.h"
#include <stdlib.h>
#include <assert.h>

static uint64_t mac_str_to_u64(const char *mac_str)
{
    unsigned int b[6] = {0};
    sscanf(mac_str, "%x:%x:%x:%x:%x:%x",
           &b[0], &b[1], &b[2], &b[3], &b[4], &b[5]);
    return ((uint64_t)b[0] << 40) | ((uint64_t)b[1] << 32) |
           ((uint64_t)b[2] << 24) | ((uint64_t)b[3] << 16) |
           ((uint64_t)b[4] << 8)  | ((uint64_t)b[5]);
}

static uint32_t ip_str_to_u32(const char *ip_str)
{
    struct in_addr addr;
    inet_aton(ip_str, &addr);
    return ntohl(addr.s_addr);
}

static void port_setup(const bf_rt_target_t *dev_tgt,
                       const switch_port_t *port_list,
                       const uint8_t port_count)
{
    bf_status_t bf_status;

    // Add and enable ports
    for (unsigned int idx = 0; idx < port_count; idx++)
    {
        bf_pal_front_port_handle_t port_hdl;
        bf_status = bf_pm_port_str_to_hdl_get(dev_tgt->dev_id,
                                              port_list[idx].fp_port,
                                              &port_hdl);
        assert(bf_status == BF_SUCCESS);
        bf_status = bf_pm_port_add(dev_tgt->dev_id, &port_hdl,
                                   BF_SPEED_10G, BF_FEC_TYP_NONE);
        assert(bf_status == BF_SUCCESS);
        bf_status = bf_pm_port_enable(dev_tgt->dev_id, &port_hdl);
        assert(bf_status == BF_SUCCESS);
        printf("Port %s is enabled successfully!\n", port_list[idx].fp_port);
    }
}

static void switchd_setup(bf_switchd_context_t *switchd_ctx, const char *prog)
{
    char conf_file[256];
    char bf_sysfs_fname[128] = "/sys/class/bf/bf0/device";
    FILE *fd;

    switchd_ctx->install_dir = strdup(getenv("SDE_INSTALL"));
    sprintf(conf_file, "%s%s%s%s",
            getenv("SDE_INSTALL"), "/share/p4/targets/tofino/", prog, ".conf");
    switchd_ctx->conf_file = conf_file;
    switchd_ctx->running_in_background = 1;
    switchd_ctx->dev_sts_thread = 1;
    switchd_ctx->dev_sts_port = 7777; // 9090?

    //    switchd_ctx->kernel_pkt = true;
    // Determine if kernel mode packet driver is loaded
    strncat(bf_sysfs_fname, "/dev_add",
            sizeof(bf_sysfs_fname) - 1 - strlen(bf_sysfs_fname));
    printf("bf_sysfs_fname %s\n", bf_sysfs_fname);
    fd = fopen(bf_sysfs_fname, "r");
    if (fd != 0)
    {
        // override previous parsing if bf_kpkt KLM was loaded
        printf("kernel mode packet driver present, forcing kpkt option!\n");
        switchd_ctx->kernel_pkt = 1;
        fclose(fd);
    }

    assert(bf_switchd_lib_init(switchd_ctx) == BF_SUCCESS);
    printf("\nbf_switchd is initialized correctly!\n");
}

static void bfrt_setup(const bf_rt_target_t *dev_tgt,
                       const bf_rt_info_hdl **bfrt_info,
                       const char *prog,
                       bf_rt_session_hdl **session)
{

    bf_status_t bf_status;

    // Get bfrtInfo object from dev_id and p4 program name
    bf_status = bf_rt_info_get(dev_tgt->dev_id, prog, bfrt_info);
    assert(bf_status == BF_SUCCESS);
    // Create a session object
    bf_status = bf_rt_session_create(session);
    assert(bf_status == BF_SUCCESS);
    printf("bfrt_info is got and session is created correctly!\n");
}

/* ti_forward: ingress_port -> egress_port (二层兜底转发) */
static void program_ti_forward(const bf_rt_info_hdl *bfrt_info,
                               bf_rt_session_hdl *session,
                               const bf_rt_target_t *dev_tgt)
{
    bf_rt_table_hdl *table;
    bf_rt_table_key_hdl *key;
    bf_rt_table_data_hdl *data;
    bf_rt_id_t kid_ingress_port;
    bf_rt_id_t aid_ai_forward;
    bf_rt_id_t did_egress_port;
    const uint32_t fwd[][2] = {{132, 133}, {133, 132}};

    assert(bf_rt_table_from_name_get(bfrt_info, "SwitchIngress.ti_forward",
                                     &table) == BF_SUCCESS);
    assert(bf_rt_table_key_allocate(table, &key) == BF_SUCCESS);
    assert(bf_rt_table_data_allocate(table, &data) == BF_SUCCESS);
    assert(bf_rt_key_field_id_get(table, "ig_intr_md.ingress_port",
                                  &kid_ingress_port) == BF_SUCCESS);
    assert(bf_rt_action_name_to_id(table, "SwitchIngress.ai_forward",
                                   &aid_ai_forward) == BF_SUCCESS);
    assert(bf_rt_data_field_id_with_action_get(table, "egress_port",
                                               aid_ai_forward,
                                               &did_egress_port) == BF_SUCCESS);

    for (unsigned i = 0; i < ARRLEN(fwd); i++)
    {
        bf_rt_table_key_reset(table, &key);
        assert(bf_rt_key_field_set_value(key, kid_ingress_port, fwd[i][0]) == BF_SUCCESS);
        bf_rt_table_action_data_reset(table, aid_ai_forward, &data);
        assert(bf_rt_data_field_set_value(data, did_egress_port, fwd[i][1]) == BF_SUCCESS);
        assert(bf_rt_table_entry_add(table, session, dev_tgt, key, data) == BF_SUCCESS);
    }
    printf("Table ti_forward is programmed successfully!\n");
}

/* ti_get_port_info: port -> gateway ip / gateway mac */
static void program_ti_get_port_info(const bf_rt_info_hdl *bfrt_info,
                                     bf_rt_session_hdl *session,
                                     const bf_rt_target_t *dev_tgt)
{
    bf_rt_table_hdl *table;
    bf_rt_table_key_hdl *key;
    bf_rt_table_data_hdl *data;
    bf_rt_id_t kid_egress_port;
    bf_rt_id_t aid_ai_get_port_info;
    bf_rt_id_t did_port_ip, did_port_mac;

    assert(bf_rt_table_from_name_get(bfrt_info, "SwitchIngress.ti_get_port_info",
                                     &table) == BF_SUCCESS);
    assert(bf_rt_table_key_allocate(table, &key) == BF_SUCCESS);
    assert(bf_rt_table_data_allocate(table, &data) == BF_SUCCESS);
    assert(bf_rt_key_field_id_get(table, "ig_md.egress_port",
                                  &kid_egress_port) == BF_SUCCESS);
    assert(bf_rt_action_name_to_id(table, "SwitchIngress.ai_get_port_info",
                                   &aid_ai_get_port_info) == BF_SUCCESS);
    assert(bf_rt_data_field_id_with_action_get(table, "port_ip",
                                               aid_ai_get_port_info,
                                               &did_port_ip) == BF_SUCCESS);
    assert(bf_rt_data_field_id_with_action_get(table, "port_mac",
                                               aid_ai_get_port_info,
                                               &did_port_mac) == BF_SUCCESS);

    for (unsigned i = 0; i < ARRLEN(GET_PORT_INFO_LIST); i++)
    {
        bf_rt_table_key_reset(table, &key);
        assert(bf_rt_key_field_set_value(key, kid_egress_port,
                                         GET_PORT_INFO_LIST[i].egress_port) == BF_SUCCESS);
        bf_rt_table_action_data_reset(table, aid_ai_get_port_info, &data);
        assert(bf_rt_data_field_set_value(data, did_port_ip,
                                          ip_str_to_u32(GET_PORT_INFO_LIST[i].port_ip)) == BF_SUCCESS);
        assert(bf_rt_data_field_set_value(data, did_port_mac,
                                          mac_str_to_u64(GET_PORT_INFO_LIST[i].port_mac)) == BF_SUCCESS);
        assert(bf_rt_table_entry_add(table, session, dev_tgt, key, data) == BF_SUCCESS);
    }
    printf("Table ti_get_port_info is programmed successfully!\n");
}

/* ti_ipv4_lpm: dst_ip/prefix -> egress_port */
static void program_ti_ipv4_lpm(const bf_rt_info_hdl *bfrt_info,
                                bf_rt_session_hdl *session,
                                const bf_rt_target_t *dev_tgt)
{
    bf_rt_table_hdl *table;
    bf_rt_table_key_hdl *key;
    bf_rt_table_data_hdl *data;
    bf_rt_id_t kid_dst_ip;
    bf_rt_id_t aid_ai_ipv4_forward;
    bf_rt_id_t did_egress_port;

    assert(bf_rt_table_from_name_get(bfrt_info, "SwitchIngress.ti_ipv4_lpm",
                                     &table) == BF_SUCCESS);
    assert(bf_rt_table_key_allocate(table, &key) == BF_SUCCESS);
    assert(bf_rt_table_data_allocate(table, &data) == BF_SUCCESS);
    assert(bf_rt_key_field_id_get(table, "hdr.ipv4.dst_ip",
                                  &kid_dst_ip) == BF_SUCCESS);
    assert(bf_rt_action_name_to_id(table, "SwitchIngress.ai_ipv4_forward",
                                   &aid_ai_ipv4_forward) == BF_SUCCESS);
    assert(bf_rt_data_field_id_with_action_get(table, "egress_port",
                                               aid_ai_ipv4_forward,
                                               &did_egress_port) == BF_SUCCESS);

    for (unsigned i = 0; i < ARRLEN(IPV4_LPM_LIST); i++)
    {
        bf_rt_table_key_reset(table, &key);
        assert(bf_rt_key_field_set_value_lpm(key, kid_dst_ip,
                                             ip_str_to_u32(IPV4_LPM_LIST[i].dst_ip),
                                             IPV4_LPM_LIST[i].match_length) == BF_SUCCESS);
        bf_rt_table_action_data_reset(table, aid_ai_ipv4_forward, &data);
        assert(bf_rt_data_field_set_value(data, did_egress_port,
                                          IPV4_LPM_LIST[i].egress_port) == BF_SUCCESS);
        assert(bf_rt_table_entry_add(table, session, dev_tgt, key, data) == BF_SUCCESS);
    }
    printf("Table ti_ipv4_lpm is programmed successfully!\n");
}

/* ti_set_dst_mac: dst_ip -> dst_mac (静态下一跳 MAC) */
static void program_ti_set_dst_mac(const bf_rt_info_hdl *bfrt_info,
                                   bf_rt_session_hdl *session,
                                   const bf_rt_target_t *dev_tgt)
{
    bf_rt_table_hdl *table;
    bf_rt_table_key_hdl *key;
    bf_rt_table_data_hdl *data;
    bf_rt_id_t kid_dst_ip;
    bf_rt_id_t aid_ai_set_dst_mac;
    bf_rt_id_t did_dst_mac;

    assert(bf_rt_table_from_name_get(bfrt_info, "SwitchIngress.ti_set_dst_mac",
                                     &table) == BF_SUCCESS);
    assert(bf_rt_table_key_allocate(table, &key) == BF_SUCCESS);
    assert(bf_rt_table_data_allocate(table, &data) == BF_SUCCESS);
    assert(bf_rt_key_field_id_get(table, "hdr.ipv4.dst_ip",
                                  &kid_dst_ip) == BF_SUCCESS);
    assert(bf_rt_action_name_to_id(table, "SwitchIngress.ai_set_dst_mac",
                                   &aid_ai_set_dst_mac) == BF_SUCCESS);
    assert(bf_rt_data_field_id_with_action_get(table, "dst_mac",
                                               aid_ai_set_dst_mac,
                                               &did_dst_mac) == BF_SUCCESS);

    for (unsigned i = 0; i < ARRLEN(SET_DST_MAC_LIST); i++)
    {
        bf_rt_table_key_reset(table, &key);
        assert(bf_rt_key_field_set_value(key, kid_dst_ip,
                                         ip_str_to_u32(SET_DST_MAC_LIST[i].dst_ip)) == BF_SUCCESS);
        bf_rt_table_action_data_reset(table, aid_ai_set_dst_mac, &data);
        assert(bf_rt_data_field_set_value(data, did_dst_mac,
                                          mac_str_to_u64(SET_DST_MAC_LIST[i].dst_mac)) == BF_SUCCESS);
        assert(bf_rt_table_entry_add(table, session, dev_tgt, key, data) == BF_SUCCESS);
    }
    printf("Table ti_set_dst_mac is programmed successfully!\n");
}

void print_upload_h(upload_h *upload)
{
    printf("upload_h:\n");
    uint32_t src_ip = ntohl(upload->src_ip);
    uint32_t dst_ip = ntohl(upload->dst_ip);
    printf("mac: %02x:%02x:%02x:%02x:%02x:%02x\n", upload->mac.addr[0], upload->mac.addr[1], upload->mac.addr[2], upload->mac.addr[3], upload->mac.addr[4], upload->mac.addr[5]);
    printf("src_ip: %d.%d.%d.%d\n", (src_ip >> 24) & 0xFF, (src_ip >> 16) & 0xFF, (src_ip >> 8) & 0xFF, src_ip & 0xFF);
    printf("dst_ip: %d.%d.%d.%d\n", (dst_ip >> 24) & 0xFF, (dst_ip >> 16) & 0xFF, (dst_ip >> 8) & 0xFF, dst_ip & 0xFF);
}

int process_packet_from_p4(p4_channel_t *channel, upload_h *upload)
{
    int rx_len = 0;

    /* Header structures */
    rx_len = recvfrom(channel->sockfd, channel->recvbuf,
                      PKTBUF_SIZE, 0, 0, 0);
    if (rx_len < 0)
    {
        printf("Recv failed\n");
        return -1;
    }

    if (rx_len == 0)
    {
        return 0;
    }

    struct ethhdr *eth_h = (struct ethhdr *)channel->recvbuf;

    if (ntohs(eth_h->h_proto) == ETHER_TYPE_UPLOAD)
    { // check polling header
        memcpy(upload, (upload_h *)((char *)eth_h + sizeof(struct ethhdr)), sizeof(upload_h));
        return rx_len - sizeof(struct ethhdr);
    } else {
        return 0;
    }
    return 0;
}

int create_p4_channel(p4_channel_t *channel)
{
    struct ifreq cpuif_req;
    struct sockaddr_ll sock_addr;
    int sock_addrlen = sizeof(sock_addr);
    char cpuif_name[IFNAMSIZ];

    /* Get interface name */
    strcpy(cpuif_name, CPUIF_NAME);

    channel->sockfd = socket(PF_PACKET, SOCK_RAW, htons(ETH_P_ALL));
    /* Open RAW socket to send on */
    if (channel->sockfd == -1)
    {
        perror("socket");
        return -1;
    }

    memset(&cpuif_req, 0, sizeof(struct ifreq));
    strncpy(cpuif_req.ifr_name, cpuif_name, IFNAMSIZ - 1);
    ioctl(channel->sockfd, SIOCGIFFLAGS, &cpuif_req);
    cpuif_req.ifr_flags |= IFF_PROMISC;
    ioctl(channel->sockfd, SIOCSIFFLAGS, &cpuif_req);

    if (setsockopt(channel->sockfd, SOL_SOCKET, SO_BINDTODEVICE,
                   cpuif_name, IFNAMSIZ - 1) == -1)
    {
        perror("SO_BINDTODEVICE");
        close(channel->sockfd);
        return -1;
    }

    /* Construct the Ethernet header */
    memset(channel->recvbuf, 0, PKTBUF_SIZE);

    return 0;
}

int main()
{
    printf("Hello, World!\n");
    switch_t iswitch;
    bf_switchd_context_t *switchd_ctx;
    bf_rt_target_t *dev_tgt = &iswitch.dev_tgt;
    const bf_rt_info_hdl *bfrt_info = 0;
    bf_rt_session_hdl **session = &iswitch.session;

    dev_tgt->dev_id = 0;
    dev_tgt->pipe_id = BF_DEV_PIPE_ALL;

    // Initialize and set the bf_switchd
    switchd_ctx = (bf_switchd_context_t *)
        calloc(1, sizeof(bf_switchd_context_t));
    if (switchd_ctx == 0)
    {
        printf("Cannot allocate switchd context\n");
        return -1;
    }
    const char *prog = "simple_forward";
    switchd_setup(switchd_ctx, prog);
    printf("\nbf_switchd is initialized successfully!\n");

    // Get BfRtInfo and create the bf_runtime session
    bfrt_setup(dev_tgt, &bfrt_info, prog, session);
    printf("bfrtInfo is got and session is created successfully!\n");

    // Set up the portable using C bf_pm api, instead of BF_RT CPP
    port_setup(dev_tgt, PORT_LIST, ARRLEN(PORT_LIST));
    printf("$PORT table is set up successfully!\n");

    // Program the forwarding tables
    program_ti_forward(bfrt_info, *session, dev_tgt);
    program_ti_get_port_info(bfrt_info, *session, dev_tgt);
    program_ti_ipv4_lpm(bfrt_info, *session, dev_tgt);
    program_ti_set_dst_mac(bfrt_info, *session, dev_tgt);

    assert(bf_rt_session_complete_operations(*session) == BF_SUCCESS);
    printf("All tables are programmed successfully!\n");

    // Set up CPU-Dataplane channel
    p4_channel_t channel;
    int status;
    status = create_p4_channel(&channel);
    if (status == 0)
    {
        printf("upload channel created\n");
    }
    upload_h upload;
    while (1)
    {
        // Receive packet
        status = process_packet_from_p4(&channel, &upload);
        if (status > 0)
        {
            printf("Debug: Recv uploading\n");
            print_upload_h(&upload);
        }
    }
    return 0;
}
