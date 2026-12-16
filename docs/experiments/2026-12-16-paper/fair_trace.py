"""Validate each steady share against per-flow receive series and plot the first HPCC trial."""
import argparse
import csv
from collections import defaultdict
import io
import json
from statistics import median
from audit import BASE,write_csv,packed,check
from plot import plt, COLORS, MUTED, save
from pathlib import Path
import numpy as np

def load_trial(root,row):
    series=defaultdict(list)
    control=defaultdict(list)
    for h in (1,2,3):
        f=packed(root/row['job']/('h%d.z'%h))['files']
        if row['algorithm']=='hpcc':
            for a in csv.DictReader(io.StringIO(f['hp-series.csv'])):
                if h==3:
                    series[int(a['id'])].append((float(a['time_s']),int(a['received_bytes'])))
            for t in csv.DictReader(io.StringIO(f['hp-control.csv'])):
                control[int(t['id'])].append((float(t['time_s']),float(t['window_bytes']),
                    float(t['utilization']),float(t['q1_cells']),float(t['q2_cells'])))
        else:
            for t,vals in json.loads(f['tcp.json'])['series']:
                for fid,b in vals.items():
                    series[int(fid)].append((t,b))
    return series,control

def run(src,root,out):
    selected=[r for r in csv.DictReader((src/'rounds.csv').open()) if r['scenario']=='fairness']
    if not selected:return
    stats=[]; bins=[]; example=None
    for row in selected:
        series,ctl=load_trial(root,row)
        edges=np.arange(10,51)/10
        rates=[]
        record={k:row[k] for k in ('order','algorithm','seed_or_repeat','bottleneck_hop','jain',
                'common_gbps','h1_gbps','h2_gbps','udp_rcvbuf','retransmissions')}
        for i in (1,2):
            t,data=zip(*series[i])
            check(t[0]<1 and t[-1]>5,'coverage',i)
            v=np.diff(np.interp(edges,t,data))*8e-8
            rates.append(v)
            check(np.isclose(np.mean(v),float(row['h%d_gbps'%i])),'steady share',i)
            w=[s[1] for s in ctl[i] if 1<=s[0]<=5]
            record['window%d_median_bytes'%i]=median(w) if w else ''
        total=rates[0]+rates[1]
        both=total>0
        share=np.divide(rates[0],total,out=np.zeros_like(total),where=both)
        record['valid_bins']=int(sum(both))
        record['under10pct_bins']=int(sum(((share<.1)|(share>.9)) & both))
        record['leader']='H1' if float(row['h1_gbps'])>float(row['h2_gbps']) else 'H2'
        stats.append(record)
        for j,t in enumerate(edges[:-1]):
            bins.append(dict(order=row['order'],start_s=t,h1_rate=rates[0][j],h2_rate=rates[1][j]))
        if not example and row['algorithm']=='hpcc':example=row,series,ctl
    write_csv(src/'fairness-audit.csv',stats)
    write_csv(src/'fairness-100ms.csv',bins)
    if not example:return
    row,series,ctl=example
    fig,axes=plt.subplots(2,1,figsize=(11.8,6.4),sharex=True)
    fig.subplots_adjust(left=.108,right=.968,top=.80,bottom=.16,hspace=.17)
    fig.text(.055,.935,'Two long flows  /  HPCC',weight='bold',size=18)
    fig.text(.055,.867,'First scheduled HPCC fairness run, no. %s. The shaded region is the common measurement interval.'%row['order'],size=10.5,color=MUTED)
    for i,c in [(1,'#27699D'),(2,'#D65929')]:
        t,data=zip(*series[i])
        edges=np.arange(0,t[-1],.1)
        v=np.diff(np.interp(edges,t,data,left=0))*8e-8
        axes[0].stairs(v,edges,color=c,label='H%d to H3'%i,lw=1.6,baseline=None)
        a=np.array(ctl[i])
        axes[1].plot(a[:,0],a[:,1]/1000,color=c,alpha=.87,lw=.8)
    axes[0].set_ylim(bottom=0)
    axes[0].set_ylabel('Received (Gbps)')
    axes[1].set_ylabel('Window (kB, log)')
    axes[1].set_yscale('log')
    axes[1].set_xlabel('Time since planned start (s)')
    for ax in axes:
        ax.axvspan(1,5,color='#E6F1F7',zorder=-4)
        ax.grid(axis='y',lw=.7,color='#DFE6E9')
        ax.margins(x=0)
    axes[0].legend(loc='lower right',ncol=2,bbox_to_anchor=(1,1.19),frameon=False)
    fig.text(.055,.05,'Top: 100 ms bins from receiver byte counts. Bottom: native sender window samples. Trailing partial bins are omitted.',
             size=9.1,color=MUTED)
    out.mkdir(exist_ok=True,parents=True)
    save(fig,out/'first-fairness-trace.png')

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--src',type=Path,default=BASE/'analysis')
    p.add_argument('--root',type=Path,default=BASE/'runs/session1/records')
    p.add_argument('--out',type=Path,default=BASE/'figures')
    a=p.parse_args()
    run(a.src,a.root,a.out)
