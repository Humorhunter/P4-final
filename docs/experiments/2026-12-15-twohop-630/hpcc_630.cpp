// Native single-thread transport for repeatable multi-flow HPCC experiments.
// Version 3: a 36-byte base followed by two compensated 24-byte INT slots.
#include <arpa/inet.h>
#include <sys/socket.h>
#include <poll.h>
#include <unistd.h>
#include <fcntl.h>
#include <chrono>
#include <cmath>
#include <cstring>
#include <cstdlib>
#include <algorithm>
#include <fstream>
#include <iostream>
#include <iomanip>
#include <map>
#include <vector>
#include <string>
#include <stdexcept>
using namespace std;
static constexpr int MSS=1200, PREFIX=84, PORT=50000;
static constexpr double RTT=.000250, NIC=1250000000., ETA=.95, WAI=1200.;
static double mono(){return chrono::duration<double>(chrono::steady_clock::now().time_since_epoch()).count();}
static double wall(){return chrono::duration<double>(chrono::system_clock::now().time_since_epoch()).count();}
static uint64_t get(const unsigned char*p,int n){uint64_t x=0;while(n--)x=(x<<8)|*p++;return x;}
static void put(unsigned char*p,uint64_t x,int n){while(n){p[--n]=x&255;x>>=8;}}
struct Sample{uint64_t ts=0,tx=0,cap=0;uint32_t q=0;unsigned port=0;bool valid=false;};
struct Segment{int len=0,retries=0;double sent=0;bool selective=false;};
struct Flow{
 uint64_t id=0,bytes=0,next=0,acked=0,received=0,rxpackets=0,duplicates=0,retrans=0,txpackets=0;
 int src=0,dst=0,stage=0; double offset=0,started=-1,ended=-1,nextsend=0;
 double window=NIC*RTT,reference=NIC*RTT,u=0,rto=.05,srtt=0,var=0,lasttrace=-1;
 uint64_t retry_bytes=0,boundary=0,ints=0,maxq=0;bool failed=false,haveu=false; Sample previous[2]; double load[2]={};
 map<uint64_t,Segment> pending; map<uint64_t,int> buffered;
};
static sockaddr_in addr(int h){sockaddr_in a{};a.sin_family=AF_INET;a.sin_port=htons(PORT);string ip=string(getenv("HPCC_LOOPBACK")?"127.0.":"192.168.")+to_string(h)+".2";inet_pton(AF_INET,ip.c_str(),&a.sin_addr);return a;}
static bool valid(const unsigned char*p,int n){
 if(n<PREFIX || get(p,4)!=0x48504343 || p[4]!=3 || (p[5]!=1&&p[5]!=2) || get(p+6,2)||get(p+34,2)||get(p+8,8)==0)return false;
 for (int hop=0;hop<2;hop++) {
    auto slot=p+36+24*hop;
    if(slot[0]!=hop+1 || slot[1]>=32 || get(slot+2,2)>511 ||
       slot[4]!=1 || get(slot+5,3)>0x7ffff || !get(slot+18,4))return false;
    uint32_t sum=0;
    for(int i=0;i<24;i+=2) sum+=get(slot+i,2);
    while(sum>>16)sum=(sum&65535)+(sum>>16);
    if(sum!=65535)return false;
 }
 return p[5]==1 ? (n==PREFIX+MSS && get(p+32,2)>0 && get(p+32,2)<=MSS) : (n==PREFIX && !get(p+32,2));
}
static void data(unsigned char*p,const Flow&f,uint64_t seq,int len){
 memset(p,0,PREFIX+MSS);put(p,0x48504343,4);p[4]=3;p[5]=1;put(p+8,f.id,8);put(p+16,seq,8);put(p+32,len,2);
 for(int i=0;i<len;i++)p[PREFIX+i]=(f.id+seq+i)&255;
}
// 与作者 UpdateRateHp 对应：队列取相邻样本最小值、按 RTT 平滑，
// ACK 跨过已发送序号边界时才提交 reference/stage；其余是 fast reaction。
static void feedback(Flow&f,const unsigned char*p,uint64_t ack){
 Sample s[2];
 uint64_t dt[2]={};
 bool init=!f.previous[0].valid, reset=init;
 for (int i=0;i<2;i++) {
    auto a=p+36+24*i;
    s[i].valid=true; s[i].port=get(a+2,2); s[i].q=get(a+5,3);
    s[i].tx=get(a+8,4); s[i].ts=get(a+12,6); s[i].cap=get(a+18,4);
    if(init)continue;
    const Sample& old=f.previous[i];
    dt[i]=(s[i].ts-old.ts)&((1ULL<<48)-1);
    if(!dt[i]||dt[i]>=(1ULL<<47)) return;
    if(dt[i]>1000000000 || old.port!=s[i].port || old.cap!=s[i].cap)reset=true;
 }
 // Both samples belong to one ACK. Never subtract timestamps across hops.
 f.ints++;
 for(int i=0;i<2;i++) {
    Sample old=f.previous[i]; f.previous[i]=s[i];
    f.maxq=max(f.maxq,uint64_t(s[i].q));
    if(reset){ f.load[i]=0; continue; }
    uint64_t db=(s[i].tx-old.tx)&0xffffffffULL;
    double measured=(double(db)*1e9/dt[i]+double(min(s[i].q,old.q))*80/RTT)/s[i].cap;
    double weight=min(1.,dt[i]/(RTT*1e9));
    f.load[i]=f.haveu ? f.load[i]+weight*(measured-f.load[i]) : measured;
 }
 if(reset){f.haveu=false; f.u=0; f.boundary=f.next; return;}
 // 两个端口分别估算负载，较拥塞的端口决定这次调窗。
 f.haveu=true; f.u=max(f.load[0],f.load[1]);
 double c=max(1e-12,f.u/ETA);int stage=f.stage+1;
 double w=f.reference+WAI;
 if(c>=1 || f.stage>=5){w=f.reference/c+WAI;stage=0;}
 f.window=min(NIC*RTT,max(WAI,w));
 if(ack>f.boundary){f.reference=f.window;f.stage=stage;f.boundary=f.next;}
}
#ifndef HPCC_TEST
int main(int argc,char**argv){try{
 if(argc<6)throw runtime_error("usage: hpcc_630 HOST PLAN.tsv START_EPOCH OUT_PREFIX TIMEOUT [drop-data-every] [drop-ack-every]");
 int host=stoi(argv[1]);double epoch=stod(argv[3]),limit=stod(argv[5]);string prefix=argv[4];
 int dropdata=argc>6?stoi(argv[6]):0,dropack=argc>7?stoi(argv[7]):0;
 map<uint64_t,Flow> fs;ifstream plan(argv[2]);Flow row;
 while(plan>>row.id>>row.src>>row.dst>>row.bytes>>row.offset){if(!row.id || row.src<1 || row.src>3 || row.dst<1 || row.dst>3 || row.src==row.dst || !row.bytes || row.offset<0)
      throw runtime_error("invalid host pair or length");
    if((row.src==host||row.dst==host) && !fs.emplace(row.id,row).second)
      throw runtime_error("duplicate flow id");}
 if(host<1||host>3||!plan.eof()||fs.empty())throw runtime_error("invalid or empty plan");
 int fd=socket(AF_INET,SOCK_DGRAM,0);if(fd<0)throw runtime_error("socket");
 int buffer=8*1024*1024;setsockopt(fd,SOL_SOCKET,SO_RCVBUF,&buffer,sizeof(buffer));setsockopt(fd,SOL_SOCKET,SO_SNDBUF,&buffer,sizeof(buffer));
 sockaddr_in local=addr(host);if(::bind(fd,(sockaddr*)&local,sizeof(local)))throw runtime_error("bind failed");
 fcntl(fd,F_SETFL,O_NONBLOCK);socklen_t optlen=sizeof(buffer);getsockopt(fd,SOL_SOCKET,SO_RCVBUF,&buffer,&optlen);
 ofstream trace(prefix+"-control.csv"),series(prefix+"-series.csv"),out(prefix+"-flows.csv");
 if(!trace||!series||!out)throw runtime_error("output open failed");
 trace<<"time_s,id,acked,window_bytes,rate_Bps,utilization,q1_cells,q2_cells,cap1_Bps,cap2_Bps,u1,u2,retransmissions\n";
 series<<"time_s,id,received_bytes,acked_bytes,tx_packets,retransmissions,rx_packets,duplicates\n";
 out<<"id,src,dst,bytes,offset,started,ended,fct_ms,launch_delay_ms,acked,received,retransmissions,tx_packets,rx_packets,duplicates,int_samples,max_queue_cells,retrans_bytes,status\n";
 trace<<setprecision(12);series<<setprecision(12);out<<setprecision(12);
 bool live=getenv("P4_LIVE_DEMO")!=nullptr;
 double zero=mono()+(epoch-wall()),nextseries=zero,all_done=-1,nicnext=zero,nextflush=zero;
 uint64_t invalid=0,datacount=0,ackcount=0,senderrors=0;size_t rr=0;
 vector<Flow*> senders;for(auto&kv:fs)if(kv.second.src==host)senders.push_back(&kv.second);
 cerr<<"READY host="<<host<<" flows="<<fs.size()<<" rcvbuf="<<buffer<<" start="<<fixed<<setprecision(6)<<epoch<<endl;
 auto sendpacket=[&](const unsigned char*p,int len,int dst){auto a=addr(dst);ssize_t n=sendto(fd,p,len,0,(sockaddr*)&a,sizeof(a));if(n==len)return true;if(errno!=EAGAIN&&errno!=EWOULDBLOCK&&errno!=ENOBUFS)throw runtime_error("sendto failed");senderrors++;return false;};
 while(true){double now=mono();if(now>zero+limit)break;
  // 有界批量收包，随后轮询所有活跃流；两方向均不会因持续发包而饥饿。
  for(int batch=0;batch<256;batch++){
   unsigned char p[2048];sockaddr_in peer{};socklen_t plen=sizeof(peer);int n=recvfrom(fd,p,sizeof(p),0,(sockaddr*)&peer,&plen);
   if(n<0){if(errno==EAGAIN||errno==EWOULDBLOCK)break;throw runtime_error("recvfrom failed");}
   now=mono();if(!valid(p,n)){invalid++;continue;}auto it=fs.find(get(p+8,8));if(it==fs.end()){invalid++;continue;}Flow&f=it->second;
   // ACK 原样回显 DATA 槽，两个方向都按原始数据目的端校验端口及物理队列。
   auto a=p+36,b=p+60;
   if(get(a+2,2)!=(f.dst==3?196u:68u) || a[1]!=(f.dst==2?1:0) ||
      get(b+2,2)!=131u+f.dst || b[1]!=8*(f.dst-1)) {invalid++; continue;}
   uint64_t seq=get(p+16,8),ack=get(p+24,8);int len=get(p+32,2);
   auto expected=addr(p[5]==1?f.src:f.dst);
   if(peer.sin_addr.s_addr!=expected.sin_addr.s_addr || peer.sin_port!=expected.sin_port){invalid++;continue;}
   if(p[5]==1){
    if(f.dst!=host||seq>=f.bytes||seq%MSS||len!=int(min(uint64_t(MSS),f.bytes-seq))){invalid++;continue;}
    bool ok=true;for(int j=0;j<MSS;j++)if(p[PREFIX+j]!=(j<len?((f.id+seq+j)&255):0)){ok=false;break;}
    if(!ok){invalid++;continue;}datacount++;if(dropdata && datacount%dropdata==0)continue;
    f.rxpackets++;
    if(seq<f.received||f.buffered.count(seq))f.duplicates++;
    else if(seq==f.received){f.received+=len;while(f.buffered.count(f.received)){auto i=f.buffered.find(f.received);f.received+=i->second;f.buffered.erase(i);}}
    else f.buffered.emplace(seq,len);
    if(f.received==f.bytes&&f.ended<0)f.ended=now-zero;
    p[5]=2;put(p+24,f.received,8);put(p+32,0,2);ackcount++;
    if(!dropack||ackcount%dropack)sendpacket(p,PREFIX,f.src);
   }else{
    if(f.src!=host||f.started<0||seq>=f.next||seq%MSS||ack>f.next||(ack!=f.bytes&&ack%MSS)){invalid++;continue;}
    if(ack<f.acked)continue;
    feedback(f,p,ack);
    auto echoed=f.pending.find(seq);
    if(echoed!=f.pending.end()){
     auto&s=echoed->second;s.selective=true;
     if(s.retries==0){double r=max(1e-6,now-s.sent);if(!f.srtt){f.srtt=r;f.var=r/2;}else{f.var=.75*f.var+.25*abs(f.srtt-r);f.srtt=.875*f.srtt+.125*r;}f.rto=min(1.,max(.005,f.srtt+max(.001,4*f.var)));}
    }
    f.acked=ack;
    while(!f.pending.empty()&&f.pending.begin()->first+f.pending.begin()->second.len<=ack)f.pending.erase(f.pending.begin());
    if(ack==f.bytes&&f.ended<0)f.ended=now-zero;
    if(now-f.lasttrace>=.005||ack==f.bytes){trace<<now-zero<<','<<f.id<<','<<ack<<','<<f.window<<','<<f.window/RTT<<','<<f.u<<','<<f.previous[0].q<<','<<f.previous[1].q<<','<<f.previous[0].cap<<','<<f.previous[1].cap<<','<<f.load[0]<<','<<f.load[1]<<','<<f.retrans<<'\n';f.lasttrace=now;}
   }
  }
  now=mono();bool work=false;double wake=now+.001;
  for(size_t k=0;k<senders.size();k++){
   Flow&f=*senders[(rr+k)%senders.size()];if(f.ended>=0||f.failed)continue;
   if(now<zero+f.offset){wake=min(wake,zero+f.offset);continue;}
   if(f.started<0){f.started=now-zero;f.nextsend=now;}
   if(!f.pending.empty()){
    auto it=find_if(f.pending.begin(),f.pending.end(),[](const auto&kv){return !kv.second.selective;});
    // 即使所有段被选择确认，仍需累计完成确认；末次 ACK 丢失可重发最老段。
    if(it==f.pending.end())it=f.pending.begin();
    auto&s=it->second;
    if(now>=s.sent+f.rto && now>=nicnext){
     if(s.retries>=16){f.failed=true;continue;}unsigned char p[PREFIX+MSS];data(p,f,it->first,s.len);
     if(sendpacket(p,sizeof(p),f.dst)){s.sent=now;s.retries++;s.selective=false;f.retrans++;f.retry_bytes+=s.len;f.txpackets++;f.rto=min(1.,f.rto*2);nicnext=now+sizeof(p)/NIC;work=true;}
    }
    wake=min(wake,s.sent+f.rto);
   }
   if(f.next<f.bytes){int len=min(uint64_t(MSS),f.bytes-f.next);
    if(f.next==f.acked||f.next+len<=f.acked+f.window){
     if(now>=f.nextsend&&now>=nicnext){unsigned char p[PREFIX+MSS];data(p,f,f.next,len);
      if(sendpacket(p,sizeof(p),f.dst)){f.pending.emplace(f.next,Segment{len,0,now,false});f.next+=len;f.txpackets++;f.nextsend=now+len/min(NIC,f.window/RTT);nicnext=now+sizeof(p)/NIC;work=true;}
     }wake=min(wake,max(f.nextsend,nicnext));
    }
   }
  }
  if(!senders.empty())rr=(rr+1)%senders.size();
  if(now>=nextseries && (fs.size()<=2||now-nextseries>=.039)){for(auto&kv:fs){auto&f=kv.second;if((f.src==host&&f.started>=0)||(f.dst==host&&f.rxpackets))series<<now-zero<<','<<f.id<<','<<f.received<<','<<f.acked<<','<<f.txpackets<<','<<f.retrans<<','<<f.rxpackets<<','<<f.duplicates<<'\n';}nextseries=now+.01;}
  if(live&&now>=nextflush){trace.flush();series.flush();nextflush=now+.05;}
  bool done=true;for(auto&kv:fs){auto&f=kv.second;if(f.src==host ? (f.acked<f.bytes&&!f.failed) : f.received<f.bytes)done=false;}
  if(done){if(all_done<0)all_done=now;if(now-all_done>=2)break;}
  if(!work&&wake-now>.00005){pollfd poller{fd,POLLIN,0};poll(&poller,1,min(1,int((wake-now)*1000)));}
 }
 unsigned failures=0;for(auto&kv:fs){auto&f=kv.second;bool ok=f.src==host?f.acked==f.bytes:f.received==f.bytes;if(!ok)failures++;
  out<<f.id<<','<<f.src<<','<<f.dst<<','<<f.bytes<<','<<f.offset<<','<<f.started<<','<<f.ended<<','<<(f.src==host&&ok?(f.ended-f.started)*1000:-1)<<','<<(f.started<0?-1:(f.started-f.offset)*1000)<<','<<f.acked<<','<<f.received<<','<<f.retrans<<','<<f.txpackets<<','<<f.rxpackets<<','<<f.duplicates<<','<<f.ints<<','<<f.maxq<<','<<f.retry_bytes<<','<<(ok?"ok":"incomplete")<<'\n';}
 cerr<<"DONE failures="<<failures<<" invalid="<<invalid<<" send_errors="<<senderrors<<" runtime="<<mono()-zero<<endl;close(fd);return failures||invalid||senderrors?2:0;
}catch(const exception&e){cerr<<"ERROR "<<e.what()<<endl;return 1;}}
#endif
