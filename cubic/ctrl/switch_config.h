#ifndef _SWITCH_CONFIG_H
#define _SWITCH_CONFIG_H

#if __TOFINO_MODE__ == 0
const switch_port_t PORT_LIST[] = {
        {"9/0"}, {"9/1"}, {"9/2"}
};

const ti_ipv4_lpm_entry_t IPV4_LPM_LIST[] = {
    {"192.168.1.0", 24, "ai_ipv4_forward", 132},
    {"192.168.2.0", 24, "ai_ipv4_forward", 133},
    {"192.168.3.0", 24, "ai_ipv4_forward", 134},
};

const ti_get_port_info_entry_t GET_PORT_INFO_LIST[] = {
    {132, "ai_get_port_info", "192.168.1.1", "8C:1F:64:69:1F:01"},
    {133, "ai_get_port_info", "192.168.2.1", "8C:1F:64:69:1F:02"},
    {134, "ai_get_port_info", "192.168.3.1", "8C:1F:64:69:1F:03"},
};

const ti_set_dst_mac_entry_t SET_DST_MAC_LIST[] = {
    {"192.168.1.2", "ai_set_dst_mac", "02:00:00:03:00:01"}, // Host A
    {"192.168.2.2", "ai_set_dst_mac", "02:00:00:03:00:02"}, // Host B
    {"192.168.3.2", "ai_set_dst_mac", "02:00:00:03:00:03"}, // Host C
};


#else
const switch_port_t  PORT_LIST[] = {
    {"1/0"}, {"2/0"}, {"3/0"},
    {"4/0"}, {"5/0"}, {"6/0"}, // {"7/0"}, {"8/0"}, // pipe of mode
};

#endif

#endif
