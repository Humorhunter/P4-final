"""Host-side bounded wire check and independent unloaded RTT measurements."""
from pathlib import Path
import re
import subprocess
import sys
import zlib
import json

class Probe:
    def __init__(self,host):
        self.host=host
        self.p=None
        self.raw=b''

    def request(self,op,*args):
        if op=='rtt':
            dst,=args
            assert dst in {1,2,3}-{self.host}
            out=subprocess.check_output(['ping','-n','-c','41','-q','-i','.02','-W','1',
                '192.168.%d.2'%dst],timeout=5,text=True)
            assert ' 0% packet loss' in out
            return out
        if op=='wire':
            mode,src,dst,token=args
            assert not self.p or self.p.poll()!=None
            assert mode in ('send','recv') and self.host==(src if mode=='send' else dst)
            assert {src,dst}<={1,2,3} and src!=dst and isinstance(token,int) and 0<token<2**63
            self.path=Path('wire-%d-%s.jsonl'%(token,mode))
            self.raw=b''
            self.p=subprocess.Popen([sys.executable,'-B','-u','probe.py',mode,str(src),str(dst),
                str(token),str(self.path),'--count','16'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
            return self.p.stdout.readline().decode().strip()
        if op=='done':
            if self.p.poll() is None:return False
            if not self.raw:
                output=self.p.stdout.read().decode()
                if self.p.returncode: raise RuntimeError(output[-310:])
                self.raw=zlib.compress(self.path.read_bytes(),9)
            return len(self.raw)
        if op=='chunk':
            start,=args
            assert 0<=start<len(self.raw)
            return self.raw[start:start+600].hex()
        raise ValueError(op)

    def close(self):
        if self.p and self.p.poll() is None:
            self.p.terminate()
            self.p.wait(timeout=3)
