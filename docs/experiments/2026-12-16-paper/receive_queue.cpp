// 仅供开启 -DRX_QUEUE 的 Linux 版本使用。数据从内核直接读入单生产者队列。
#include <atomic>
#include <thread>
#include <mutex>
#include <condition_variable>
#include <memory>

namespace fast {
class Receiver {
    static constexpr unsigned SLOTS=256;
    struct Frame { Packets packets; int n=0; };
    unique_ptr<Frame[]> slots;
    int fd;
    Packets& direct;
    alignas(64) atomic<uint64_t> written{0};
    alignas(64) atomic<uint64_t> read{0};
    atomic<bool> stopping{false},failed{false},waiting{false};
    mutex lock;
    condition_variable cv;
    thread reader;
    uint64_t peak=0,full=0;
    void notify() {
        if(waiting.load()){
            lock_guard<mutex> guard(lock);
            cv.notify_one();
        }
    }
    void produce() {
        try {
            pollfd p{fd,POLLIN,0};
            uint64_t w=0;
            while(!stopping.load(memory_order_relaxed)) {
                uint64_t used=w-read.load(memory_order_acquire);
                if(used==SLOTS){
                    ++full;
                    this_thread::yield();
                    continue;
                }
                auto& frame=slots[w%SLOTS];
                int n=frame.packets.receive(fd);
                if(!n){
                    poll(&p,1,1);
                    continue;
                }
                frame.n=n;
                peak=max(peak,used+1);
                written.store(++w);
                notify();
            }
        } catch(...) {
            failed.store(true);
            notify();
        }
    }
public:
    Receiver(int f,Packets& io,bool sink):fd(f),direct(io) {
        if(sink){
            slots.reset(new Frame[SLOTS]);
            reader=thread([this]{produce();});
        }
    }
    Receiver(const Receiver&)=delete;
    void stop(){
        if(reader.joinable()){
            stopping.store(true);
            reader.join();
            for(size_t i=0;i<SLOTS;++i){
                direct.rx_calls+=slots[i].packets.rx_calls;
                direct.rx_messages+=slots[i].packets.rx_messages;
            }
        }
    }
    ~Receiver(){stop();}
    void finish(){
        stop();
        if(failed.load()) throw runtime_error("receiver exited");
        cerr<<"QUEUE enabled="<<bool(slots)<<" peak_batches="<<peak<<" full_polls="<<full
            <<" pending="<<written.load()-read.load()<<endl;
        if(written.load()!=read.load()) throw runtime_error("receiver not drained");
    }
    int take(Packets*& in){
        if(!slots){in=&direct;return direct.receive(fd);}
        if(failed.load()) throw runtime_error("receiver failed");
        auto r=read.load(memory_order_relaxed);
        if(written.load(memory_order_acquire)==r) return 0;
        auto& frame=slots[r%SLOTS];
        in=&frame.packets;
        return frame.n;
    }
    // ACK iov 直接引用输入帧，所以必须等 sendmmsg 全部返回再释放。
    void release(){
        if(slots) read.fetch_add(1,memory_order_release);
    }
    void rest(){
        if(!slots){
            pollfd p{fd,POLLIN,0};
            poll(&p,1,1);
            return;
        }
        unique_lock<mutex> guard(lock);
        waiting.store(true);
        cv.wait_for(guard,chrono::milliseconds(1),[this]{
            return written.load()!=read.load() || failed.load();
        });
        waiting.store(false);
    }
};
} // namespace fast
