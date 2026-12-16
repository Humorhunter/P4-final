#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdbool.h>
#include <unistd.h>
#include <signal.h>
#include <string.h>
#include <time.h>
#include <bf_switchd/bf_switchd.h>
#include <tofino/bf_pal/bf_pal_port_intf.h>
#include <bf_rt/bf_rt_init.h>
#include <bf_rt/bf_rt_session.h>
#include <bf_rt/bf_rt_table.h>
#include <bf_rt/bf_rt_table_key.h>
#include <bf_rt/bf_rt_table_data.h>

#define TRY(call) do { int err=(call); if (err) { \
  fprintf(stderr,"ERROR %s rc=%d\n",#call,err); return 1; } } while (0)
static bf_rt_session_hdl *session;
static const bf_rt_info_hdl *info;
static const bf_rt_target_t target={.dev_id=0,.pipe_id=0xffff,.prsr_id=0xff,.direction=0xff};
static volatile sig_atomic_t interrupted;
static void stop(int sig) { (void)sig; interrupted=1; }

typedef struct { const char *name; uint64_t value; } field_t;

static int add(const char *name,const char *action,const field_t *keys,const field_t *data) {
    const bf_rt_table_hdl *table;
    bf_rt_table_key_hdl *key;
    bf_rt_table_data_hdl *value;
    bf_rt_id_t id,aid;
    TRY(bf_rt_table_from_name_get(info,name,&table));
    TRY(bf_rt_action_name_to_id(table,action,&aid));
    TRY(bf_rt_table_key_allocate(table,&key));
    TRY(bf_rt_table_action_data_allocate(table,aid,&value));
    for (;keys->name;keys++) {
        TRY(bf_rt_key_field_id_get(table,keys->name,&id));
        TRY(bf_rt_key_field_set_value(key,id,keys->value));
    }
    for (;data->name;data++) {
        TRY(bf_rt_data_field_id_with_action_get(table,data->name,aid,&id));
        TRY(bf_rt_data_field_set_value(value,id,data->value));
    }
#ifdef BFRT_GENERIC_FLAGS
    TRY(bf_rt_table_entry_add(table,session,&target,0,key,value));
#else
    TRY(bf_rt_table_entry_add(table,session,&target,key,value));
#endif
    TRY(bf_rt_table_key_deallocate(key));
    TRY(bf_rt_table_data_deallocate(value));
    return 0;
}

static int route(int in,int out,uint32_t src,uint32_t dst,uint64_t mac,bool dry) {
    field_t k[]={{"ig.ingress_port",in},{"h.ip.src",src},{"h.ip.dst",dst},{NULL}};
    field_t d[]={{"port",out},{"src_mac",0x020000106000ULL+out},{"dst_mac",mac},{NULL}};
    if (in==out || !mac || (mac & (1ULL<<40))) return 1;
    printf("ROUTE in=%d out=%d src=%08x dst=%08x dmac=%012llx\n",in,out,src,dst,(unsigned long long)mac);
    return dry ? 0 : add("pipe.Ig.links","Ig.route",k,d);
}

static int tables(int up,int down,uint64_t peer,uint64_t dest,bool dry) {
    if (!dry) {
        TRY(bf_rt_info_get(0,"second106",&info));
        TRY(bf_rt_session_create(&session));
    }
    // Dedicated /32 test destinations. Use the actual MAC of the next hop.
    for (unsigned i=1;i<=2;i++) {
        uint32_t sender=0xc0a80002u+(i<<8);
        TRY(route(up,down,sender,0xc0a86a02u,dest,dry));
        TRY(route(down,up,0xc0a86a02u,sender,peer,dry));
    }
    field_t k[]={{"eg.egress_port",down},{NULL}};
    field_t d[]={{"capacity_Bps",1250000000ULL},{NULL}};
    if (!dry) {
        TRY(add("pipe.Eg.capacities","Eg.set_cap",k,d));
        TRY(bf_rt_session_complete_operations(session));
    }
    printf("CAPACITY egress=%d bytes_per_sec=1250000000\n",down);
    return 0;
}

static int counters(int port) {
    uint64_t stats[BF_NUM_RMON_COUNTERS]={0};
    int up=0;
    bf_loopback_mode_e mode;
    TRY(bf_pal_port_oper_state_get(0,port,&up));
    TRY(bf_pal_port_loopback_mode_get(0,port,&mode));
    if (!up || mode!=BF_LPBK_NONE) {
        fprintf(stderr,"UNUSABLE dev=%d up=%d loopback=%d\n",port,up,mode);
        return 1;
    }
    TRY(bf_pal_port_all_stats_get(0,port,stats));
    printf("PORT epoch=%lld dev=%d up=1 loopback=0 rx_ok=%llu tx_ok=%llu\n",
        (long long)time(NULL),port,
        (unsigned long long)stats[bf_mac_stat_FramesReceivedOK],
        (unsigned long long)stats[bf_mac_stat_FramesTransmittedOK]);
    return 0;
}

static int probe(int up,int down,uint64_t peer,uint64_t dest) {
    static bf_switchd_context_t ctx;
    static char conf[1024];
    ctx.install_dir=getenv("SDE_INSTALL");
    if (!ctx.install_dir || snprintf(conf,sizeof conf,"%s/share/p4/targets/tofino/second106.conf",
                  ctx.install_dir)>=(int)sizeof conf || access(conf,R_OK)) return 3;
    ctx.running_in_background=true;
    ctx.bfshell_local_only=true;
    ctx.conf_file=conf;
    TRY(bf_switchd_lib_init(&ctx));
    bf_dev_port_t ports[2];
    for (int i=0;i<2;i++) {
        char name[16]; snprintf(name,sizeof name,"%d/0",i+1);
        TRY(bf_pal_port_str_to_dev_port_map(0,name,&ports[i]));
        if (ports[i]!=132+i) return 4;
    }
    TRY(tables(up,down,peer,dest,false));
    int rc=1,added=0,enabled=0;
    for (int i=0;i<2;i++) {
        if (bf_pal_port_add(0,ports[i],BF_SPEED_10G,BF_FEC_TYP_NONE)) goto out;
        added++;
        if (bf_pal_port_autoneg_policy_set(0,ports[i],PM_AN_FORCE_DISABLE)) goto out;
        if (bf_pal_port_enable(0,ports[i])) goto out;
        enabled++;
    }
    int stable=0;
    for(int n=0;n<60 && !interrupted;n++){
        int a=0,b=0;
        if (bf_pal_port_oper_state_get(0,up,&a)||bf_pal_port_oper_state_get(0,down,&b))goto out;
        stable = a && b ? stable+1 : 0;
        if (n%5==0 || stable) printf("BRINGUP second=%d upstream=%d downstream=%d\n",n,a,b);
        if (stable>=3) {
            if (counters(up)||counters(down)) goto out;
            puts("LINKS_UP verify using paired captures");
            rc=0;
            for (int t=0;t<600 && !interrupted;t+=2) {
                sleep(2);
                if (counters(up)||counters(down)) {rc=1;break;}
            }
            break;
        }
        sleep(1);
    }
out:
    while (enabled) if (bf_pal_port_disable(0,ports[--enabled])) rc=1;
    while (added) if (bf_pal_port_del(0,ports[--added])) rc=1;
    return rc;
}

static int mac_arg(char *s,uint64_t *v) {
    if (strlen(s)!=12 || strspn(s,"0123456789abcdefABCDEF")!=12) return 1;
    *v=strtoull(s,NULL,16);
    return !*v || (*v&(1ULL<<40));
}
int main(int argc,char **argv) {
    setbuf(stdout,NULL);
    if (argc!=5 || (strcmp(argv[1],"--plan") && strcmp(argv[1],"--cold")) ||
        (strcmp(argv[2],"132") && strcmp(argv[2],"133"))) {
        fprintf(stderr,"link106 --plan|--cold UPSTREAM_DEV PEER_MAC_HEX DEST_MAC_HEX\n");return 2;
    }
    int up=atoi(argv[2]),down=265-up;
    uint64_t peer,dest;
    if(mac_arg(argv[3],&peer)||mac_arg(argv[4],&dest)||peer==dest) return 2;
    if (!strcmp(argv[1],"--plan")) return tables(up,down,peer,dest,true);
    if (geteuid() || access("/dev/bf0",R_OK|W_OK)) return 3;
    signal(SIGINT,stop);signal(SIGTERM,stop);
    return probe(up,down,peer,dest);
}
