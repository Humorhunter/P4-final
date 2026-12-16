#define FAST_TEST
#define RX_QUEUE
#include "hpcc_fast.cpp"
#include <cassert>

int main(){
    constexpr uint64_t n=32771;
    int s[2];
    assert(!socketpair(AF_UNIX,SOCK_DGRAM,0,s));
    Packets io;
    Receiver queue(s[1],io,true);
    thread producer([&]{
        for(uint64_t seq=0;seq<n;++seq){
            unsigned char msg[128]{};
            put(msg,seq,8);
            put(msg+120,~seq,8);
            if(send(s[0],msg,sizeof(msg),0)!=sizeof(msg)) abort();
        }
    });
    // 消费者故意退让，检查队列跨圈后仍按序交付，且释放前的内存没有变化。
    this_thread::sleep_for(chrono::milliseconds(35));
    uint64_t expected=0;
    while(expected<n){
        Packets* frame=nullptr;
        int batch=queue.take(frame);
        if(!batch){queue.rest();continue;}
        for(int j=0;j<batch;++j){
            assert(frame->input[j].msg_len==128);
            assert(get(frame->buf[j].data(),8)==expected);
            if(expected%4096==0) this_thread::sleep_for(chrono::milliseconds(1));
            assert(get(frame->buf[j].data()+120,8)==~expected);
            ++expected;
        }
        queue.release();
    }
    producer.join();
    queue.finish();
    assert(io.rx_messages==n);
    close(s[0]);
    close(s[1]);
    cout<<"in_order="<<expected<<" integrity=ok"<<endl;
}
