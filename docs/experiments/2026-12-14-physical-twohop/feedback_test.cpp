// Synthetic INT inputs exercise the real DATA/ACK codec and window update.
#define HPCC_TEST
#include "hpcc_physical.cpp"
#include <cassert>
static void slot(unsigned char* p,int i,uint64_t t,uint64_t bytes,uint64_t cap=125000000) {
    p+=36+40*i;
    memset(p,0,40);
    put(p,i+1,2); put(p+2,i?downstream:135,2); put(p+6,1,2);
    put(p+12,bytes&0xffffffff,8); put(p+20,t&((1ULL<<48)-1),8); put(p+28,cap,8);
    uint32_t sum=0;
    for(int j=0;j<40;j+=2) sum+=get(p+j,2);
    while(sum>>16)sum=(sum&65535)+(sum>>16);
    put(p+36,~sum,2);
}
int main(int argc,char**argv) {
    assert(argc==3);
    downstream=stoul(argv[2]);
    assert(downstream==132 || downstream==133);
    assert(ntohl(addr(3).sin_addr.s_addr)==0xc0a86a02);
    ifstream plan(argv[1]); Flow row;
    uint64_t flows=0,bytes=0,segments=0;
    unsigned char p[PREFIX+MSS];
    while(plan>>row.id>>row.src>>row.dst>>row.bytes>>row.offset) {
        assert(row.dst==3 && (row.src==1||row.src==2));
        Flow f=row;
        flows++;
        for(uint64_t seq=0;seq<f.bytes;seq+=MSS) {
            int len=min<uint64_t>(MSS,f.bytes-seq);
            data(p,f,seq,len);
            assert(p[4]==1);
            assert(!valid(p,sizeof p));
            slot(p,0,segments*250000+123,segments*29000);
            assert(!valid(p,sizeof p));
            slot(p,1,segments*250000+719,segments*24000);
            assert(valid(p,sizeof p));
            p[5]=2; put(p+24,seq+len,8); put(p+32,0,2);
            assert(valid(p,PREFIX));
            f.next=seq+len; feedback(f,p,f.next);
            assert(f.ints==seq/MSS+1);
            if(seq) assert(f.haveu && f.load[0]>f.load[1]);
            bytes+=len; segments++;
        }
    }
    assert(plan.eof() && flows==300);
    cout<<"SYNTHETIC codec flows="<<flows<<" bytes="<<bytes<<" segments="<<segments<<"\n";
    Flow f; f.id=1; data(p,f,0,1); p[5]=2; put(p+32,0,2);
    uint64_t t=(1ULL<<48)-50000,tx=(1ULL<<32)-100;
    auto feed=[&](unsigned k,unsigned a,unsigned b,uint64_t cap=125000000) {
        slot(p,0,t+k*250000,tx+a,cap);
        slot(p,1,900+k*250000,tx+b);
        f.next=1200*(k+1);put(p+24,f.next,8);
        assert(valid(p,PREFIX));feedback(f,p,f.next);
    };
    feed(0,0,0);
    feed(1,31250,15625);
    assert(f.haveu && f.u==1 && f.load[1]==.5 && f.window<NIC*RTT);
    cout<<"step=1 u1="<<f.load[0]<<" u2="<<f.load[1]<<" window="<<f.window<<"\n";
    feed(2,46875,46875);
    assert(f.u==1 && f.load[0]==.5 && f.load[1]==1);
    cout<<"step=2 u1="<<f.load[0]<<" u2="<<f.load[1]<<" window="<<f.window<<"\n";
    auto n=f.ints;feed(2,46875,46875);feed(1,31250,15625);assert(f.ints==n);
    feed(3,62500,62500,250000000);assert(!f.haveu);
    p[84]^=1; assert(!valid(p,PREFIX));
    p[84]^=1; p[4]=2; assert(!valid(p,PREFIX));
    p[4]=1; downstream=265-downstream; assert(!valid(p,PREFIX));
    cout<<"PASS migration wrap duplicate stale capacity_reset corrupt_slot\n";
}
