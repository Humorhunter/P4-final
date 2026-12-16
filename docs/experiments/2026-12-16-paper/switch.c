// P4-101 临时双跳程序。沿用 hpcc_ctrl 的板卡、SDE 与端口初始化流程。
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdbool.h>
#include <unistd.h>
#include <string.h>
#include <bf_switchd/bf_switchd.h>
#include <bf_pm/bf_pm_intf.h>
#include <tofino/bf_pal/bf_pal_port_intf.h>

#define TRY(x) do { int rc=(x); if(rc) {fprintf(stderr,"%s rc=%d\n",#x,rc); return 1;} } while(0)
int main(int argc, char **argv) {
    static bf_switchd_context_t ctx;
    setbuf(stdout,NULL);
    if (argc!=2 || geteuid()!=0 || access(argv[1],R_OK)) return 2;
    ctx.install_dir=getenv("SDE_INSTALL");
    if(!ctx.install_dir || strcmp(ctx.install_dir,"/root/bf-sde-9.13.0/install"))return 2;
    ctx.conf_file=argv[1];
    ctx.running_in_background=1;
    ctx.dev_sts_thread=1;
    ctx.dev_sts_port=7777;
    ctx.kernel_pkt=access("/sys/class/bf/bf0/device/dev_add",F_OK)==0;
    TRY(bf_switchd_lib_init(&ctx));
    for(int i=0;i<3;i++){
        bf_pal_front_port_handle_t h;
        bf_dev_port_t dev;
        char name[8];
        snprintf(name,sizeof(name),"9/%d",i);
        TRY(bf_pm_port_str_to_hdl_get(0,name,&h));
        TRY(bf_pal_port_str_to_dev_port_map(0,name,&dev));
        if((int)dev!=132+i) return 3;
        TRY(bf_pm_port_add(0,&h,BF_SPEED_10G,BF_FEC_TYP_NONE));
        TRY(bf_pm_port_enable(0,&h));
        printf("ENABLED front=%s dev=%d\n",name,(int)dev);
    }
    // 68、196 是驱动的内部回流口，不作为前面板 MAC 重新创建。
    TRY(bf_pal_port_add(0,64,BF_SPEED_10G,BF_FEC_TYP_NONE));
    TRY(bf_pal_port_enable(0,64));
    puts("PERF_SWITCH_READY");
    for (;;) pause();
}
