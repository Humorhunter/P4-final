"""Bounded run on the assigned 101. Refuse unexpected processes or active traffic."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
OLD=ROOT/'hpcc/hpcc_ctrl'
NEW=HERE/'.build/perf_switch'
OLD_CONF=Path('/root/bf-sde-9.13.0/install/share/p4/targets/tofino/hpcc_int.conf')
OLD_PIPE=Path('/root/bf-sde-9.13.0/install/share/tofinopd/hpcc_int/pipe')
WATCH={'hpcc_ctrl','contrl_test','bf_switchd','r2_switch','switchd','perf_switch'}


def demand(ok,reason):
    if not ok:
        raise RuntimeError(reason)


def running():
    result={}
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            name=(proc/'comm').read_text().strip()
            if name in WATCH and (proc/'exe').exists():
                result[int(proc.name)]=(proc/'exe').resolve()
        except FileNotFoundError:
            continue
    return result


def hashes():
    return {str(p.name):hashlib.sha256(p.read_bytes()).hexdigest() for p in
            (OLD,OLD_CONF,OLD_PIPE/'context.json',OLD_PIPE/'tofino.bin',NEW)}


def invoke(mode,file,idle=False):
    cmd=[sys.executable,'-B','control.py',mode,str(file)]
    if idle:
        cmd.append('--idle')
    subprocess.run(cmd,cwd=HERE,check=True,timeout=22)


def ready(child,mode,filename):
    for _ in range(13):
        time.sleep(3)
        demand(child.poll() is None, 'controller exited '+str(child.returncode))
        try:
            invoke(mode,filename)
            return
        except subprocess.CalledProcessError:
            continue
    raise RuntimeError('ports did not come up')


def launch(exe,folder):
    old=exe==OLD
    argv=[str(exe)] if old else [str(exe),str(HERE/'.build/perf630.conf')]
    demand(not running(),'controller already present')
    with (folder/('restored.log' if old else 'dual.log')).open('xb') as out:
        return subprocess.Popen(argv,cwd=OLD.parent if old else folder,stdin=subprocess.DEVNULL,
                                stdout=out,stderr=subprocess.STDOUT,start_new_session=True)


def run(a):
    demand(Path('/sys/class/bf/bf0/device/vendor').read_text().strip()=='0x1d1c','wrong ASIC')
    demand(Path('/sys/class/bf/bf0/device/device').read_text().strip()=='0x0010','wrong chip')
    demand(ROOT==Path('/home/cx-li23/p4-final') and os.geteuid()==0,'wrong workspace')
    subprocess.run(['sha256sum','-c','.build/hashes'],check=True,cwd=HERE)
    current=running()
    demand(current=={a.pid:OLD},'wrong controller '+str(current))
    demand(Path('/proc/%d/cwd'%a.pid).resolve()==OLD.parent,'unknown working directory')
    demand(Path('/proc/%d/cmdline'%a.pid).read_bytes().rstrip(b'\0') in
           [b'./hpcc_ctrl',str(OLD).encode()],'unexpected controller arguments')
    nic=Path('/sys/class/net/enp4s0f0')
    demand((nic/'address').read_text().strip()=='00:90:fb:7d:60:41' and
           not int((nic/'flags').read_text(),16)&1,'unexpected CPU interface')
    directory=HERE/'runs'/a.name
    directory.mkdir()
    files=hashes()
    (directory/'binaries.json').write_text(json.dumps(files,indent=2)+'\n')
    before=directory/'before.json'
    invoke('baseline',before,True)
    demand(json.loads(before.read_text())==json.loads((HERE/'runs/precheck.json').read_text()),
           'precheck changed')
    print('SAFE_TO_SWITCH',flush=True)
    if not a.start:
        return
    demand(running()==current and files==hashes(),'state changed')
    dual=None
    old_stopped=False
    def finish(*_):
        raise InterruptedError('bounded test interrupted')
    signal.signal(signal.SIGHUP,signal.SIG_IGN)
    signal.signal(signal.SIGTERM,finish)
    try:
        os.kill(a.pid,signal.SIGTERM)
        old_stopped=True
        for _ in range(50):
            if not running():
                break
            time.sleep(.2)
        demand(not running(),'original controller did not stop')
        time.sleep(2)
        subprocess.run(['ip','link','set','dev',nic.name,'up'],check=True)
        dual=launch(NEW,directory)
        print('NEW_PID',dual.pid,flush=True)
        time.sleep(13)
        ready(dual,'sample',directory/'initial.json')
        invoke('first',directory/'first.json')
        print('EXPERIMENT_READY',flush=True)
        deadline=time.monotonic()+a.seconds
        while time.monotonic()<deadline and not (directory/'finish').exists():
            demand(dual.poll() is None,'controller exited')
            time.sleep(1)
        invoke('sample',directory/'end.json')
    finally:
        signal.signal(signal.SIGTERM,signal.SIG_IGN)
        signal.signal(signal.SIGINT,signal.SIG_IGN)
        if dual and dual.poll() is None:
            # 只停止本轮启动的子进程，绝不按名字批量终止进程。
            dual.terminate()
            try:
                dual.wait(timeout=15)
            except subprocess.TimeoutExpired:
                dual.kill()
                dual.wait(timeout=8)
        if old_stopped:
            subprocess.run(['ip','link','set','dev',nic.name,'down'],check=False)
            time.sleep(2)
            if running()==current:
                print('ORIGINAL_STILL_RUNNING')
            else:
                demand(not running(),'another controller appeared')
                demand(hashes()==files,'unexpected binary change')
                # 恢复的服务必须能正常接收后续 SIGTERM。
                signal.signal(signal.SIGTERM,signal.SIG_DFL)
                signal.signal(signal.SIGINT,signal.default_int_handler)
                restored=launch(OLD,directory)
                print('RESTORE_PID',restored.pid,flush=True)
                time.sleep(13)
                ready(restored,'baseline',directory/'after.json')
                demand(json.loads(before.read_text())==json.loads((directory/'after.json').read_text()),
                       'restore readback mismatch')
                demand(not int((nic/'flags').read_text(),16)&1,'CPU link restore mismatch')
                print('BASELINE_RESTORED',restored.pid,flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('pid',type=int)
    p.add_argument('name')
    p.add_argument('--start',action='store_true')
    p.add_argument('--seconds',type=int,default=600)
    a=p.parse_args()
    if not a.name.replace('-','').isalnum() or not 60<=a.seconds<=21600:
        p.error('invalid run name or duration')
    with (HERE/'runs/window.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        run(a)
