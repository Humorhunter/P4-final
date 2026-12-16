#define FAST_TEST
#include "hpcc_fast.cpp"
#include <cassert>
int main(){
    Payload p;
    Stream f;
    f.bytes=1000000000;
    unsigned char left[PREFIX+MSS],right[PREFIX+MSS];
    size_t comparisons=0;
    for(int id=1;id<=256;id++){
        f.id=id;
        for(int len=1;len<=MSS;len++){
            uint64_t seq=uint64_t(len)*MSS;
            ::data(left,f,seq,len);
            p.make(right,f,seq,len);
            assert(!memcmp(left,right,sizeof(left)));
            assert(p.equal(right,f,seq,len));
            right[PREFIX+len-1]^=1;
            assert(!p.equal(right,f,seq,len));
            right[PREFIX+len-1]^=1;
            if(len<MSS){
                right[PREFIX+len]=1;
                assert(!p.equal(right,f,seq,len));
            }
            ++comparisons;
        }
    }
    f.acked=f.next=0;
    for(int n=0;n<3000;n++){
        while(f.allowance()){
            f.slot(f.next)=Segment{MSS,0,double(f.next),false};
            f.next+=MSS;
        }
        assert(f.next-f.acked==260*MSS);
        assert(f.oldest()==f.acked && f.slot(f.acked).sent==double(f.acked));
        f.slot(f.acked).selective=true;
        assert(f.oldest()==f.acked+MSS);
        f.acked+=MSS;
    }
    for(auto i=f.acked;i<f.next;i+=MSS) f.slot(i).selective=true;
    assert(f.oldest()==f.acked);
    Scheduler q;
    f.id=1;
    q.lookup={nullptr,&f};
    q.schedule(f,2,0);q.schedule(f,3,0);
    q.activate(2);assert(q.ready.empty());
    q.activate(3);assert(q.timers.empty() && q.ready.size()==1);
    q.schedule(f,3,4);assert(q.ready.size()==1);
    q.ready.pop_front();f.queued=false;q.schedule(f,8,7);
    q.schedule(f,NEVER,7);assert(q.timers.empty());
    cout<<"payload_comparisons="<<comparisons<<" corruption_checks=passed ring_advances=3000 scheduler=passed\n";
}
