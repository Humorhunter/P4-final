// Linux 实验容器。沿用基线的 v3 报文校验、计时与逐 ACK 的 HPCC 控制律。
#define HPCC_TEST
#include "hpcc_630.cpp"
#include <array>
#include <deque>
#include <set>
#include <limits>
#include <cerrno>

namespace fast {
constexpr unsigned RING = 512;
static_assert((RING & (RING - 1)) == 0 && (RING-1)*MSS > NIC*RTT,
              "send window must fit in the segment ring");
constexpr int BURST=16;
constexpr double NEVER=numeric_limits<double>::infinity();

// 载荷是一串模 256 的连续字节。保留末段零填充和逐字节验证。
struct Payload {
    array<unsigned char,MSS+256> pattern{};
    array<unsigned char,MSS> zero{};
    Payload() {
        for (size_t i=0;i<pattern.size();++i) pattern[i]=static_cast<unsigned char>(i);
    }
    const unsigned char* at(uint64_t id,uint64_t seq) const {
        return pattern.data()+((id+seq)&255);
    }
    void make(unsigned char* p,const Flow& f,uint64_t seq,int len) const {
        memset(p,0,PREFIX);
        put(p,0x48504343,4);
        p[4]=3; p[5]=1;
        put(p+8,f.id,8); put(p+16,seq,8); put(p+32,len,2);
        memcpy(p+PREFIX,at(f.id,seq),len);
        if(len<MSS) memset(p+PREFIX+len,0,MSS-len);
    }
    bool equal(const unsigned char* p,const Flow& f,uint64_t seq,int len) const {
        return len>0 && len<=MSS && !memcmp(p+PREFIX,at(f.id,seq),len)
               && (len==MSS || !memcmp(p+PREFIX+len,zero.data(),MSS-len));
    }
};

struct Stream : Flow {
    // 只有 [acked,next) 中的段可访问。窗口最多约 261 段，旧 ACK 不会命中新槽。
    array<Segment,RING> segment{};
    double due=NEVER;
    bool queued=false;
    Segment& slot(uint64_t seq) { return segment[(seq/MSS)&(RING-1)]; }
    uint64_t oldest() {
        for(uint64_t i=acked;i<next;i+=MSS) if(!slot(i).selective) return i;
        return acked;
    }
    int allowance() const {
        int len=static_cast<int>(min<uint64_t>(MSS,bytes-next));
        return next==acked || next+len<=acked+window ? len : 0;
    }
    double deadline() {
        if(failed || ended>=0) return NEVER;
        double t=allowance()?nextsend:NEVER;
        if(acked<next) t=min(t,slot(oldest()).sent+rto);
        return t;
    }
};

// 到期的流按顺序轮转，每次只允许一个 DATA 占用 NIC。没有等待定时器的全表扫描。
struct Scheduler {
    set<pair<double,uint64_t>> timers;
    deque<Stream*> ready;
    vector<Stream*> lookup;
    void schedule(Stream& f,double t,double now) {
        if(f.queued || t==f.due) return;
        if(f.due!=NEVER) timers.erase({f.due,f.id});
        f.due=NEVER;
        if(t==NEVER) return;
        if(t<=now) {
            f.queued=true;
            ready.push_back(&f);
        } else {
            f.due=t;
            timers.emplace(t,f.id);
        }
    }
    void activate(double now) {
        while(!timers.empty() && timers.begin()->first<=now) {
            auto it=timers.begin();
            auto* f=lookup[it->second];
            timers.erase(it);
            f->due=NEVER;
            f->queued=true;
            ready.push_back(f);
        }
    }
};

struct Packets {
    array<array<unsigned char,2048>,BURST> buf;
    sockaddr_in peer[BURST]{};
    iovec incoming[BURST]{},outgoing[BURST]{};
    mmsghdr input[BURST]{},output[BURST]{};
    sockaddr_in address[4]{};
    int count=0;
    uint64_t rx_calls=0,rx_messages=0,ack_calls=0,ack_messages=0,tx_calls=0,blocked=0;
    Packets(){
        for(int i=1;i<=3;i++) address[i]=addr(i);
        for(int i=0;i<BURST;i++){
            incoming[i]={buf[i].data(),buf[i].size()};
            input[i].msg_hdr.msg_name=&peer[i];
            input[i].msg_hdr.msg_namelen=sizeof(peer[i]);
            input[i].msg_hdr.msg_iov=&incoming[i];
            input[i].msg_hdr.msg_iovlen=1;
            output[i].msg_hdr.msg_iov=&outgoing[i];
            output[i].msg_hdr.msg_iovlen=1;
            output[i].msg_hdr.msg_namelen=sizeof(sockaddr_in);
        }
    }
    int receive(int fd){
        ++rx_calls;
        int n=recvmmsg(fd,input,BURST,MSG_DONTWAIT,nullptr);
        if(n>=0){rx_messages+=n;return n;}
        if(errno==EAGAIN || errno==EWOULDBLOCK || errno==EINTR) return 0;
        throw runtime_error("recvmmsg");
    }
    void ack(unsigned char* p,int dst,uint64_t offset){
        p[5]=2;
        put(p+24,offset,8);
        put(p+32,0,2);
        outgoing[count]={p,PREFIX};
        output[count].msg_hdr.msg_name=&address[dst];
        ++count;
    }
    // 只合并已收到的包所需的系统调用，不等待凑批。处理部分成功，逐个 ACK 原样回显。
    void flush(int fd){
        int done=0,stalls=0;
        while(done<count){
            ++ack_calls;
            int sent=sendmmsg(fd,output+done,count-done,MSG_DONTWAIT);
            if(sent>0){done+=sent;ack_messages+=sent;continue;}
            if(sent<0 && errno==EINTR) continue;
            if(sent<0 && (errno==EAGAIN || errno==ENOBUFS)){
                ++blocked;
                pollfd w{fd,POLLOUT,0};
                if(++stalls>8 || poll(&w,1,2)<=0) throw runtime_error("ACK backpressure");
                continue;
            }
            throw runtime_error("sendmmsg");
        }
        count=0;
    }
    bool send(int fd,unsigned char* p,int dst){
        ++tx_calls;
        ssize_t n=sendto(fd,p,PREFIX+MSS,MSG_DONTWAIT,
                         reinterpret_cast<sockaddr*>(&address[dst]),sizeof(sockaddr_in));
        if(n==PREFIX+MSS) return true;
        if(n<0 && (errno==EAGAIN || errno==ENOBUFS || errno==EINTR)) {
            ++blocked;
            return false;
        }
        throw runtime_error("sendto");
    }
};
} // namespace fast

#ifdef RX_QUEUE
#include "receive_queue.cpp"
#endif

using namespace fast;
#ifndef FAST_TEST
int main(int argc,char**argv) try {
    if(argc<6) throw runtime_error("HOST PLAN START_EPOCH PREFIX LIMIT [drop-data-every] [drop-ack-every]");
    int host=stoi(argv[1]);
    double epoch=stod(argv[3]),limit=stod(argv[5]);
    string prefix=argv[4];
    int dropdata=argc>6?stoi(argv[6]):0,dropack=argc>7?stoi(argv[7]):0;
    map<uint64_t,Stream> fs;
    ifstream plan(argv[2]);
    Flow row;
    while(plan>>row.id>>row.src>>row.dst>>row.bytes>>row.offset){
        if(!row.id || row.id>65535 || row.src<1 || row.src>3 || row.dst<1 || row.dst>3 ||
           row.src==row.dst || !row.bytes || row.offset<0 || !isfinite(row.offset))
            throw runtime_error("invalid input");
        if(row.src==host || row.dst==host) {
            auto result=fs.try_emplace(row.id);
            if(!result.second) throw runtime_error("duplicate id");
            static_cast<Flow&>(result.first->second)=row;
        }
    }
    if(host<1 || host>3 || !plan.eof() || fs.empty()) throw runtime_error("invalid plan");
    int fd=socket(AF_INET,SOCK_DGRAM|SOCK_NONBLOCK,0);
    if(fd<0) throw runtime_error("socket");
    int buffer=8*1024*1024;
    if(setsockopt(fd,SOL_SOCKET,SO_RCVBUF,&buffer,sizeof(buffer)) ||
       setsockopt(fd,SOL_SOCKET,SO_SNDBUF,&buffer,sizeof(buffer))) throw runtime_error("buffer");
    Packets io;
    if(::bind(fd,reinterpret_cast<sockaddr*>(&io.address[host]),sizeof(sockaddr_in))) throw runtime_error("bind");
    socklen_t optlen=sizeof(buffer);
    if(getsockopt(fd,SOL_SOCKET,SO_RCVBUF,&buffer,&optlen)) throw runtime_error("rcvbuf");
    ofstream trace(prefix+"-control.csv"),series(prefix+"-series.csv"),out(prefix+"-flows.csv");
    if(!trace || !series || !out) throw runtime_error("output open failed");
    trace<<"time_s,id,acked,window_bytes,rate_Bps,utilization,q1_cells,q2_cells,cap1_Bps,cap2_Bps,u1,u2,retransmissions\n";
    series<<"time_s,id,received_bytes,acked_bytes,tx_packets,retransmissions,rx_packets,duplicates\n";
    out<<"id,src,dst,bytes,offset,started,ended,fct_ms,launch_delay_ms,acked,received,retransmissions,tx_packets,rx_packets,duplicates,int_samples,max_queue_cells,retrans_bytes,status\n";
    trace<<setprecision(12); series<<setprecision(12); out<<setprecision(12);
    double zero=mono()+(epoch-wall()),nextseries=zero,all_done=-1,nicnext=zero;
    uint64_t invalid=0,datacount=0,ackcount=0,failures=0,errors=0;
    size_t unfinished=fs.size();
    Scheduler sched;
    Payload payload;
    sched.lookup.resize(fs.rbegin()->first+1);
    for(auto& kv:fs) {
        Stream& f=kv.second;
        sched.lookup[f.id]=&f;
        if(f.src==host){
            f.nextsend=zero+f.offset;
            sched.schedule(f,f.nextsend,mono());
        }
    }
    cerr<<"READY host="<<host<<" flows="<<fs.size()<<" rcvbuf="<<buffer<<" start="<<fixed<<setprecision(6)<<epoch<<endl;

    // 收到 ACK 仍逐包更新两跳反馈和 RTT，缓存仅按累计确认推进。
    auto on_ack=[&](Stream& f,const unsigned char* p,uint64_t seq,uint64_t ack,double now){
        if(f.src!=host || f.started<0 || seq>=f.next || seq%MSS || ack>f.next ||
           (ack!=f.bytes && ack%MSS)){++invalid;return;}
        if(ack<f.acked) return;
        feedback(f,p,ack);
        if(seq>=f.acked){
            auto& sent=f.slot(seq);
            sent.selective=true;
            if(!sent.retries){
                double r=max(1e-6,now-sent.sent);
                if(!f.srtt){f.srtt=r;f.var=r/2;}
                else{f.var=.75*f.var+.25*abs(f.srtt-r);f.srtt=.875*f.srtt+.125*r;}
                f.rto=min(1.,max(.005,f.srtt+max(.001,4*f.var)));
            }
        }
        f.acked=ack;
        if(ack==f.bytes && f.ended<0){f.ended=now-zero;--unfinished;}
        if(now-f.lasttrace>=.005 || ack==f.bytes) {
            trace<<now-zero<<','<<f.id<<','<<ack<<','<<f.window<<','<<f.window/RTT<<','<<f.u
                 <<','<<f.previous[0].q<<','<<f.previous[1].q<<','<<f.previous[0].cap<<','
                 <<f.previous[1].cap<<','<<f.load[0]<<','<<f.load[1]<<','<<f.retrans<<'\n';
            f.lasttrace=now;
        }
        sched.schedule(f,f.deadline(),now);
    };

#ifdef RX_QUEUE
    Receiver rx(fd,io,any_of(fs.begin(),fs.end(),[&](const auto& kv){return kv.second.dst==host;}));
#endif
#ifdef RX_SPIN
    // 数据到达后短暂轮询，空闲和结束后的两秒等待仍能睡眠。
    double spin_until=-1;
#endif
    auto consume=[&](Packets& input,int i) {
        auto* p=input.buf[i].data();
        if(!valid(p,input.input[i].msg_len) || (input.input[i].msg_hdr.msg_flags & MSG_TRUNC)){
            ++invalid;return;
        }
        uint64_t id=get(p+8,8);
        if(id>=sched.lookup.size() || !sched.lookup[id]){++invalid;return;}
        auto& f=*sched.lookup[id];
        auto a=p+36,b=p+60;
        auto& expected=io.address[p[5]==1?f.src:f.dst];
        if(get(a+2,2)!=(f.dst==3?196u:68u) || a[1]!=(f.dst==2?1:0) ||
           get(b+2,2)!=131u+f.dst || b[1]!=8*(f.dst-1) ||
           input.peer[i].sin_addr.s_addr!=expected.sin_addr.s_addr || input.peer[i].sin_port!=expected.sin_port){
            ++invalid;return;
        }
        uint64_t seq=get(p+16,8);
        if(p[5]==2){on_ack(f,p,seq,get(p+24,8),mono());return;}
        int len=get(p+32,2);
        if(f.dst!=host || seq>=f.bytes || seq%MSS || len!=int(min<uint64_t>(MSS,f.bytes-seq))
           || !payload.equal(p,f,seq,len)){++invalid;return;}
        ++datacount;
        if(dropdata && datacount%dropdata==0) return;
        ++f.rxpackets;
        if(seq<f.received) ++f.duplicates;
        else if(seq==f.received){
            f.received+=len;
            while(!f.buffered.empty() && f.buffered.begin()->first==f.received){
                f.received+=f.buffered.begin()->second;
                f.buffered.erase(f.buffered.begin());
            }
        }else if(!f.buffered.emplace(seq,len).second) ++f.duplicates;
        if(f.received==f.bytes && f.ended<0){f.ended=mono()-zero;--unfinished;}
        ++ackcount;
        if(!dropack || ackcount%dropack) io.ack(p,f.src,f.received);
    };

    auto transmit=[&](Stream& f,double now){
        if(f.ended>=0 || f.failed) return;
        if(f.started<0) f.started=now-zero;
        bool retry=false;
        uint64_t seq=f.next;
        int len=f.allowance();
        if(f.acked<f.next) {
            auto old=f.oldest();
            auto& seg=f.slot(old);
            if(now>=seg.sent+f.rto) {
                if(seg.retries>=16){f.failed=true;--unfinished;return;}
                seq=old;len=seg.len;retry=true;
            }
        }
        // ACK 到达可能让已在队列里的流暂时不能发送，重新检查可发窗口。
        if(len && (retry || now>=f.nextsend)){
            unsigned char p[PREFIX+MSS];
            payload.make(p,f,seq,len);
            if(io.send(fd,p,f.dst)){
                auto& seg=f.slot(seq);
                if(retry){
                    seg.sent=now;++seg.retries;seg.selective=false;
                    ++f.retrans; f.retry_bytes+=len; f.rto=min(1.,2*f.rto);
                } else {
                    seg=Segment{len,0,now,false};
                    f.next+=len;
                    f.nextsend=now+len/min(NIC,f.window/RTT);
                }
                ++f.txpackets;
                nicnext=now+sizeof(p)/NIC;
            } else ++errors;
        }
        sched.schedule(f,f.deadline(),now);
    };

    while(true) {
        double now=mono();
        if(now>zero+limit || (all_done>=0 && now-all_done>=2)) break;
        Packets* input=&io;
#ifdef RX_QUEUE
        int batch=rx.take(input);
#else
        int batch=io.receive(fd);
#endif
        for(int i=0;i<batch;i++) consume(*input,i);
        io.flush(fd);
#ifdef RX_SPIN
        if(batch) spin_until=mono()+.000050;
#endif
#ifdef RX_QUEUE
        if(batch) rx.release();
#endif
        now=mono();
        sched.activate(now);
        bool sent=false;
        if(!sched.ready.empty() && now>=nicnext){
            Stream* f=sched.ready.front();
            sched.ready.pop_front();f->queued=false;
            transmit(*f,now);
            sent=true;
        }
        if(now>=nextseries && (fs.size()<=2 || now-nextseries>=.039)){
            for(auto& kv:fs) {
                auto& f=kv.second;
                if((f.src==host && f.started>=0) || (f.dst==host && f.rxpackets))
                    series<<now-zero<<','<<f.id<<','<<f.received<<','<<f.acked<<','
                          <<f.txpackets<<','<<f.retrans<<','<<f.rxpackets<<','<<f.duplicates<<'\n';
            }
            nextseries=now+.01;
        }
        if(!unfinished && all_done<0) all_done=now;
        if(!sent && batch==0 && sched.ready.empty()) {
            double remaining=sched.timers.empty()?NEVER:sched.timers.begin()->first-now;
            if(remaining>=.001) {
#ifdef RX_SPIN
                if(now<spin_until) continue;
#endif
#ifdef RX_QUEUE
                rx.rest();
#else
                pollfd p{fd,POLLIN,0};
                poll(&p,1,1);
#endif
            }
        }
    }
#ifdef RX_QUEUE
    rx.finish();
#endif
    for(auto& kv:fs){
        auto& f=kv.second;
        bool ok=f.src==host?f.acked==f.bytes:f.received==f.bytes;
        if(!ok) ++failures;
        out<<f.id<<','<<f.src<<','<<f.dst<<','<<f.bytes<<','<<f.offset<<','<<f.started<<','<<f.ended
           <<','<<(f.src==host && ok?(f.ended-f.started)*1000:-1)
           <<','<<(f.started<0?-1:(f.started-f.offset)*1000)<<','<<f.acked<<','<<f.received
           <<','<<f.retrans<<','<<f.txpackets<<','<<f.rxpackets<<','<<f.duplicates
           <<','<<f.ints<<','<<f.maxq<<','<<f.retry_bytes<<','<<(ok?"ok":"incomplete")<<'\n';
    }
    cerr<<"IO recv_calls="<<io.rx_calls<<" rx="<<io.rx_messages<<" ack_calls="<<io.ack_calls
        <<" ack_sent="<<io.ack_messages<<" data_in="<<ackcount<<" tx_calls="<<io.tx_calls
        <<" blocked="<<io.blocked<<endl;
    if(!dropack && io.ack_messages!=ackcount) ++errors;
    cerr<<"DONE failures="<<failures<<" invalid="<<invalid<<" send_errors="<<errors
        <<" runtime="<<mono()-zero<<endl;
    close(fd);
    return failures || invalid || errors ? 2 : 0;
} catch(const exception& e){
    cerr<<"ERROR "<<e.what()<<endl;
    return 1;
}
#endif
