"""Relay a new P4 demo's JSON lines over an existing read-only SSH connection."""
import argparse
import json
from pathlib import Path
import re
import shlex
import subprocess

READER=r"""
import sys,time,pathlib
root=pathlib.Path(sys.argv[1])
deadline=time.monotonic()+int(sys.argv[2])
path=None
offset=0
while time.monotonic()<deadline:
    if path is None:
        paths=list(root.glob('demo/*/panel.jsonl'))
        if len(paths)>1:
            raise RuntimeError('choose a new demonstration window')
        if not paths:
            time.sleep(.1)
            continue
        path=paths[0]
    completed=any(path.parent.glob('r131-*/ok.json'))
    if any(path.parent.glob('r131-*/failure.txt')):
        raise RuntimeError('run failed')
    with path.open('rb') as f:
        f.seek(offset)
        for line in f:
            if not line.endswith(b'\n'):
                break
            sys.stdout.buffer.write(line)
            sys.stdout.buffer.flush()
            offset+=len(line)
    if completed:
        break
    time.sleep(.025)
else:
    raise TimeoutError('demo did not finish')
"""


def relay(window,output,ssh,seconds):
    if not re.fullmatch('[a-zA-Z0-9-]+',window) or not ssh or ssh[0]!='ssh':
        raise ValueError('expected a window name and ssh command')
    root='/home/cx-li23/p4-final/docs/experiments/2026-12-15-twohop-630/runs/'+window
    cmd=shlex.join(['python3','-u','-B','-c',READER,root,str(seconds)])
    with output.open('xb') as dst, subprocess.Popen(ssh+[cmd],stdout=subprocess.PIPE) as src:
        n=0
        for line in src.stdout:
            row=json.loads(line)
            if not isinstance(row['time_s'],(int,float)) or not row['terminal']:
                raise ValueError('invalid observation')
            dst.write(line)
            dst.flush()
            n+=1
            if n==1 or n%10==0:
                print('frame',n,'time',round(row['time_s'],3),flush=True)
        if src.wait()!=0 or not n:
            raise RuntimeError('incomplete stream')
    output.with_suffix('.done').touch(exist_ok=False)
    print('frames',n,'saved',output,flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('window')
    p.add_argument('output',type=Path)
    p.add_argument('--seconds',type=int,default=180)
    p.add_argument('ssh',nargs=argparse.REMAINDER)
    a=p.parse_args()
    relay(a.window,a.output,a.ssh,a.seconds)
