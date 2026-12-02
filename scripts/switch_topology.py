#!/usr/bin/env python3
"""BFRT 既有端口整形与状态采集。只绑定现有流水线，不初始化 switchd。"""
import argparse
import json
import os
import signal
import sys
import time
from pathlib import Path
from topology import DEFAULT_CONFIG, load_config


def connect(cfg, client_id):
    # 按实际 Python 版本寻找 SDE 的 client，找不到时给出明确提示。
    sde = os.environ.get('SDE_INSTALL')
    if sde:
        base = Path(sde)/'lib'
        # 扩展模块绑定 Python ABI，只加载当前解释器版本，避免混入 3.7/3.10。
        folder = base / ('python%d.%d' % sys.version_info[:2]) / 'site-packages'
        if folder.is_dir():
            sys.path.insert(0, str(folder)); sys.path.insert(0,str(folder/'tofino'))
    try:
        import bfrt_grpc.client as gc
    except ImportError as e:
        raise RuntimeError('Use the SDE Python environment with bfrt_grpc.client installed') from e
    interface = gc.ClientInterface(grpc_addr=cfg['bfrt_address'], client_id=client_id, device_id=cfg['device_id'])
    interface.bind_pipeline_config(cfg['pipeline'])
    return gc, interface, interface.bfrt_info_get(cfg['pipeline'])


def find_table(info, suffix, fields):
    # 以实际 schema 判定，只接受唯一匹配；不猜其它版本字段。
    matches = []
    for name in info.table_dict:
        if name.endswith(suffix):
            table = info.table_get(name)
            if set(fields) <= set(table.info.data_field_name_list_get()) and 'dev_port' in table.info.key_field_name_list_get():
                matches.append(table)
    if len(matches) != 1:
        raise RuntimeError(f'Expected one {suffix} table with {fields}; run inspect and reconcile installed SDE schema')
    return matches[0]


def tables(info):
    return (find_table(info, '.tm.port.sched_shaping', ['max_rate','max_burst_size','provisioning']),
            find_table(info, '.tm.port.sched_cfg', ['max_rate_enable']))


def read_entry(gc, table, target, port):
    key = table.make_key([gc.KeyTuple('dev_port', port)])
    result = list(table.entry_get(target,[key],{'from_hw':True}))
    if len(result) != 1: raise RuntimeError('Expected a single port row')
    return result[0][0].to_dict()


def data_tuple(gc, field, value):
    if isinstance(value,bool): return gc.DataTuple(field,bool_val=value)
    if isinstance(value,str): return gc.DataTuple(field,str_val=value)
    if isinstance(value,int): return gc.DataTuple(field,value)
    raise ValueError(f'Unsupported field value for {field}: {value!r}')


def write_entry(gc, table, target, port, values):
    key=table.make_key([gc.KeyTuple('dev_port',port)])
    data=table.make_data([data_tuple(gc,k,v) for k,v in values.items()])
    table.entry_mod(target,[key],[data])


def snapshot(gc, info, cfg):
    shape,sched=tables(info)
    rows=[]
    for name,h in cfg['hosts'].items():
        target=gc.Target(device_id=cfg['device_id'],pipe_id=h['pipe_id'])
        a=read_entry(gc,shape,target,h['dev_port']); b=read_entry(gc,sched,target,h['dev_port'])
        rows.append({'host':name,'dev_port':h['dev_port'],'pipe_id':h['pipe_id'],
                     'shape':{k:a[k] for k in ['max_rate','max_burst_size','provisioning']},
                     'sched':{'max_rate_enable':b['max_rate_enable']}})
    return {'schema_version':1,'created_epoch':time.time(),'pipeline':cfg['pipeline'],
            'device_id':cfg['device_id'],'address':cfg['bfrt_address'],'ports':rows}


def restore(gc, info, cfg, saved):
    if saved.get('schema_version')!=1 or saved['pipeline']!=cfg['pipeline'] or saved['device_id']!=cfg['device_id'] or saved['address']!=cfg['bfrt_address']:
        raise ValueError('Snapshot targets a different device/pipeline')
    expected={(h['dev_port'],h['pipe_id']) for h in cfg['hosts'].values()}
    if {(r['dev_port'],r['pipe_id']) for r in saved['ports']}!=expected or len(saved['ports'])!=len(expected):
        raise ValueError('Snapshot port set does not match config')
    for row in saved['ports']:
        if set(row['shape']) != {'max_rate','max_burst_size','provisioning'} or set(row['sched']) != {'max_rate_enable'}:
            raise ValueError('Snapshot has unexpected writable fields')
        if not isinstance(row['sched']['max_rate_enable'],bool):
            raise ValueError('Snapshot enable flag must be boolean')
    shape,sched=tables(info)
    errors=[]
    for row in saved['ports']:
        try:
            target=gc.Target(device_id=cfg['device_id'],pipe_id=row['pipe_id'])
            # 先设置速率再恢复开关，不对端口执行删除/重建。
            write_entry(gc,shape,target,row['dev_port'],row['shape'])
            write_entry(gc,sched,target,row['dev_port'],row['sched'])
            a=read_entry(gc,shape,target,row['dev_port']);b=read_entry(gc,sched,target,row['dev_port'])
            if any(a[k]!=v for k,v in row['shape'].items()) or any(b[k]!=v for k,v in row['sched'].items()):
                raise RuntimeError('Restored readback mismatch')
        except Exception as e: errors.append({'port':row['dev_port'],'error':str(e)})
    if errors: raise RuntimeError('Restore incomplete: '+json.dumps(errors))


def apply_profile(gc,info,cfg,profile,backup):
    if cfg.get('rate_unit')!='kbps': raise ValueError('Expected documented non-PPS kbps rate unit')
    rates=cfg['shaping_profiles'][profile]
    if set(rates)!=set(cfg['hosts']) or any(not isinstance(v,int) or v<=0 or v>10000000 for v in rates.values()):
        raise ValueError('Invalid 10G port shaping profile')
    saved=snapshot(gc,info,cfg)
    # SDE 9.13 的 unit=BPS 表示按比特速率计量，max_rate 的数值单位为 kbps。
    # 仅接受真机验证过的 BPS 枚举；未知或 PPS 模式拒绝配置。
    shape,sched=tables(info)
    for h in cfg['hosts'].values():
        target=gc.Target(device_id=cfg['device_id'],pipe_id=h['pipe_id'])
        current=read_entry(gc,shape,target,h['dev_port'])
        if current.get('unit') != 'BPS':
            raise RuntimeError('Cannot verify unit=BPS from shaping schema; inspect before applying')
    path=Path(backup);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x') as f:
        json.dump(saved,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
    try:
        for name,h in cfg['hosts'].items():
            target=gc.Target(device_id=cfg['device_id'],pipe_id=h['pipe_id'])
            write_entry(gc,shape,target,h['dev_port'],{'max_rate':rates[name],'max_burst_size':cfg['burst_bytes']})
            write_entry(gc,sched,target,h['dev_port'],{'max_rate_enable':True})
        result=snapshot(gc,info,cfg)
        for row in result['ports']:
            wanted=rates[row['host']]
            if not row['sched']['max_rate_enable'] or abs(row['shape']['max_rate']-wanted)>max(10000,wanted*0.01):
                raise RuntimeError('Hardware shaping readback outside 1%/10000-kbps tolerance')
        return result
    except BaseException:
        restore(gc,info,cfg,saved)
        raise


def capture(gc, info, cfg):
    """查询所有当前 pipe 的队列行，保存原始键；不硬编码 pg_queue。"""
    result={'time_epoch':time.time(),'monotonic_ns':time.monotonic_ns(),'tables':{}}
    for name in ['$PORT','$PORT_STAT','tf1.tm.port.cfg','tf1.tm.queue.map','tf1.tm.counter.queue']:
        try:
            table=info.table_get(name)
            rows=[]
            if name.startswith('$PORT'):
                keys=[table.make_key([gc.KeyTuple('$DEV_PORT',h['dev_port'])]) for h in cfg['hosts'].values()]
                targets=[(gc.Target(device_id=cfg['device_id']),keys,None)]
            else:
                targets=[(gc.Target(device_id=cfg['device_id'],pipe_id=p),None,p) for p in sorted({h['pipe_id'] for h in cfg['hosts'].values()})]
            for target,keys,pipe_id in targets:
                for data,key in table.entry_get(target,keys,{'from_hw':True}):
                    row={'key':key.to_dict(),'data':data.to_dict()}
                    if not name.startswith('$PORT'): row['pipe_id']=pipe_id
                    rows.append(row)
            result['tables'][name]=rows
        except Exception as e:
            result['tables'][name]={'error':str(e)}
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',default=str(DEFAULT_CONFIG));parser.add_argument('--client-id',type=int,required=True)
    sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('inspect');sub.add_parser('snapshot')
    ap=sub.add_parser('apply');ap.add_argument('--profile',required=True);ap.add_argument('--backup',required=True)
    rp=sub.add_parser('restore');rp.add_argument('--backup',required=True)
    cp=sub.add_parser('capture');cp.add_argument('--output',required=True);cp.add_argument('--seconds',type=float,default=0);cp.add_argument('--interval',type=float,default=1)
    args=parser.parse_args();cfg=load_config(args.config)
    if args.command=='capture' and (args.seconds<0 or args.interval<=0):parser.error('Invalid sampling interval/duration')
    gc,interface,info=connect(cfg,args.client_id)
    try:
        if args.command=='inspect':
            for name in sorted(info.table_dict):
                if '.tm.port.sched' in name:
                    t=info.table_get(name)
                    print(json.dumps({'table':name,'keys':t.info.key_field_name_list_get(),'fields':t.info.data_field_name_list_get()}))
        elif args.command=='snapshot': print(json.dumps(snapshot(gc,info,cfg),indent=2))
        elif args.command=='apply':
            # SIGTERM 进入异常路径，尝试恢复已保存配置。
            def interrupted(signum,frame): raise KeyboardInterrupt('Interrupted while shaping')
            signal.signal(signal.SIGTERM,interrupted)
            print(json.dumps(apply_profile(gc,info,cfg,args.profile,args.backup),indent=2))
        elif args.command=='restore':
            restore(gc,info,cfg,json.loads(Path(args.backup).read_text()))
            print(json.dumps(snapshot(gc,info,cfg),indent=2))
        else:
            out=Path(args.output);out.parent.mkdir(parents=True,exist_ok=True)
            deadline=time.monotonic()+args.seconds
            with out.open('x') as f:
                while True:
                    start=time.monotonic();row=capture(gc,info,cfg);row['query_seconds']=time.monotonic()-start
                    f.write(json.dumps(row)+'\n');f.flush()
                    if any(isinstance(v,dict) and 'error' in v for v in row['tables'].values()):
                        raise RuntimeError('Some counter queries failed; errors saved in output')
                    remaining=deadline-time.monotonic()
                    if remaining<=0:break
                    time.sleep(min(max(0,args.interval-(time.monotonic()-start)),remaining))
    finally:
        interface.tear_down_stream()

if __name__=='__main__':
    main()
