#define FAST_TEST
#include "hpcc_fast.cpp"
#include <cassert>
using namespace fast;
int main(){
 capacity[1]=128000000;capacity[2]=256000000;
 RTT=.000256;
 unsigned char p[PREFIX+MSS]={};
 Flow f;f.id=1;f.next=1200;f.reference=32000;
 Payload payload;
 payload.make(p,f,0,1200);
 assert(!valid(p,sizeof(p)));
 auto form=[&](unsigned timestamp,unsigned first,unsigned second,unsigned path=0x2033){
    put(p+36,path,2);
    for(int i=0;i<2;i++)put(p+38+8*i,(1ULL<<60)|((uint64_t(timestamp)&0xffffff)<<36)
        |(uint64_t((i?second:first)&0xfffff)<<16),8);
    unsigned v=0;
    for(int i=36;i<PREFIX;i+=2)v+=get(p+i,2);
    while(v>>16)v=(v&65535)+(v>>16);
    put(p+34,65535-v,2);
    assert(valid(p,sizeof(p)));
 };
 // 首个区间跨越 TS 和 txBytes 的回绕，单跳负载分别为 1.25 与 0.25。
 form(0xffffff-500,0xfffff-2,0xfffff-3);feedback(f,p,1200,0);
 form(16000-501,320-3,64-4);feedback(f,p,1200,.000256);
 assert(abs(f.u-1.25)<1e-8 && f.winner==1 && f.reference==32000);
 // 下一段时间第一跳缓解、第二跳拥塞。两个区间都必须选择最大负载。
 form(24000-501,352-3,224-4);f.next=3600;feedback(f,p,2400,.000384);
 assert(f.winner==2 && abs(f.u-1.25)<1e-8 && abs(f.weight-.5)<1e-8);
 assert(abs(f.window-(32000*.95/1.25+WAI))<1e-6 && f.reference==f.window);
 // 路径变化只建新基线，不相减。
 form(26000,365,235,0x2032);feedback(f,p,3600,.000416);
 assert(!f.haveu && f.resets==1 && f.updates==2);
 p[48]^=1;assert(!valid(p,sizeof(p)));
 assert(path_word(1,2)==0x2022);
 crossing=true;assert(path_word(1,2)==0x2023 && path_word(2,3)==0x2032);
 cout<<"PASS v4 checksum, TS/TX wrap, max before EWMA, reference window, path change"<<endl;
}
