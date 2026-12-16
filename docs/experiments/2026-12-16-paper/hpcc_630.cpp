// HPCC Fig. 7 + Algorithm 1 on our reliable UDP transport.
#include <arpa/inet.h>
#include <sys/socket.h>
#include <poll.h>
#include <unistd.h>
#include <fcntl.h>
#include <chrono>
#include <cmath>
#include <cstring>
#include <algorithm>
#include <fstream>
#include <iostream>
#include <iomanip>
#include <map>
#include <vector>
#include <string>
#include <stdexcept>
using namespace std;
static constexpr int MSS=1200, PREFIX=54, PORT=50000;
// 论文实验参数：W_AI=80 B，eta=0.95，maxStage=5。T 由空载探测固定。
static constexpr double NIC=1250000000., ETA=.95, WAI=80.;
static double RTT=.000250;
static uint64_t capacity[16]{};
static bool crossing=false;
static void parameters(int argc,char**argv) {
 if(argc!=11) throw runtime_error("HOST PLAN EPOCH PREFIX LIMIT DROP_DATA DROP_ACK RTT_US CROSS CAPACITY_CSV");
 RTT=stod(argv[8])*1e-6;
 if(!(RTT>=1e-5 && RTT<=.001))throw runtime_error("RTT out of range");
 crossing=stoi(argv[9])==1;
 string codes=argv[10]; size_t i=1,pos=0;
 while(pos<codes.size()){
    size_t k=codes.find(',',pos);
    if(i>15)throw runtime_error("capacity table");
    auto v=stoull(codes.substr(pos,k-pos));
    if(!v||v>NIC)throw runtime_error("capacity");
    capacity[i++]=v;
    if(k==string::npos)break;
    pos=k+1;
 }
}
static double mono(){return chrono::duration<double>(chrono::steady_clock::now().time_since_epoch()).count();}
static double wall(){return chrono::duration<double>(chrono::system_clock::now().time_since_epoch()).count();}
static uint64_t get(const unsigned char*p,int n){uint64_t x=0;while(n--)x=(x<<8)|*p++;return x;}
static void put(unsigned char*p,uint64_t x,int n){while(n){p[--n]=x&255;x>>=8;}}
struct Sample{uint64_t ts=0,tx=0,cap=0;uint32_t q=0;unsigned path=0;bool valid=false;};
struct Segment{int len=0,retries=0;double sent=0;bool selective=false;};
struct Flow{
 uint64_t id=0,bytes=0,next=0,acked=0,received=0,rxpackets=0,duplicates=0,retrans=0,txpackets=0;
 int src=0,dst=0,stage=0; double offset=0,started=-1,ended=-1,nextsend=0;
 double window=NIC*RTT,reference=NIC*RTT,u=0,rto=.05,srtt=0,var=0,lasttrace=-1;
 uint64_t retry_bytes=0,boundary=0,ints=0,maxq=0;bool failed=false,haveu=false; Sample previous[2]; double load[2]={};
 double last_sample=-1,weight=0,instant=0;
 uint64_t resets=0,updates=0;
 unsigned winner=0; map<uint64_t,int> buffered;
};
static sockaddr_in addr(int h){sockaddr_in a{};a.sin_family=AF_INET;a.sin_port=htons(PORT);string ip=string(getenv("HPCC_LOOPBACK")?"127.0.":"192.168.")+to_string(h)+".2";inet_pton(AF_INET,ip.c_str(),&a.sin_addr);return a;}

static unsigned path_word(int src,int dst) {
 unsigned a=dst;
 if(crossing && src==1 && dst==2)a=3;
 if(crossing && src==2 && dst==3)a=2;
 return 0x2000|(dst<<4)|a;
}
static bool valid(const unsigned char*p,int n){
 if(n<PREFIX || get(p,4)!=0x48504343 || p[4]!=4 || (p[5]!=1&&p[5]!=2) ||
    get(p+6,2) || get(p+8,8)==0 || p[36]>>4!=2)return false;
 if(!capacity[p[38]>>4] || !capacity[p[46]>>4])return false;
 uint32_t sum=0;
 for(int i=34;i<PREFIX;i+=2) sum+=get(p+i,2);
 while(sum>>16)sum=(sum&65535)+(sum>>16);
 if(sum!=65535)return false;
 return p[5]==1 ? (n==PREFIX+MSS && get(p+32,2)>0 && get(p+32,2)<=MSS) : (n==PREFIX && !get(p+32,2));
}
static Sample decode(const unsigned char*p,unsigned i){
 auto a=p+38+8*i;
 Sample s;
 s.valid=true; s.path=get(p+36,2);
 s.cap=capacity[a[0]>>4];
 s.ts=(get(a,4)>>4)&0xffffff;
 s.tx=get(a+3,3)&0xfffff;
 s.q=get(a+6,2);
 return s;
}
// Algorithm 1 第 3 至 9 行。先选当前最大值，使用获胜链路的时间差更新唯一的 U。
static void feedback(Flow&f,const unsigned char*p,uint64_t ack,double now){
 Sample s[2]={decode(p,0),decode(p,1)};
 bool reset=f.last_sample<0 || now-f.last_sample>=.10;
 uint64_t dt[2]={};
 for(int i=0;i<2;i++){
    auto& old=f.previous[i];
    if(!old.valid || old.path!=s[i].path || old.cap!=s[i].cap)reset=true;
    dt[i]=((s[i].ts-old.ts)&0xffffff)*16;
    if(!dt[i] || dt[i]>=(1u<<27))reset=true;
 }
 ++f.ints;
 f.last_sample=now;
 for(int i=0;i<2;i++){
    Sample old=f.previous[i]; f.previous[i]=s[i];
    f.maxq=max(f.maxq,uint64_t(s[i].q));
    if(reset){ f.load[i]=0; continue; }
    uint64_t db=((s[i].tx-old.tx)&0xfffff)*128;
    f.load[i]=(db*1e9/dt[i]+double(min(old.q,s[i].q))*80/RTT)/s[i].cap;
 }
 if(reset){
    if(f.ints>1) ++f.resets;
    f.haveu=false; f.u=f.instant=f.weight=0; f.winner=0; f.boundary=f.next;
    return;
 }
 int j=(f.load[1]>f.load[0])?1:0;
 f.winner=j+1;
 f.weight=min(1.,dt[j]/(RTT*1e9));
 f.instant=f.load[j];
 f.u=(1-f.weight)*f.u+f.weight*f.instant;
 f.haveu=true; ++f.updates;
 bool commit=ack>f.boundary;
 double w=f.reference+WAI;
 int stage=f.stage+1;
 if(f.u>=ETA || f.stage>=5){
    w=f.reference*ETA/max(f.u,1e-12)+WAI;
    stage=0;
 }
 f.window=min(NIC*RTT,max(WAI,w));
 if(commit){f.reference=f.window;f.stage=stage;f.boundary=f.next;}
}
