"""Plot the verified summaries only. No switch connection is needed."""
import argparse
from collections import defaultdict
import csv
import gzip
import json
from pathlib import Path
import statistics

import matplotlib
matplotlib.use('Agg')
from matplotlib import pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import FuncFormatter
import numpy as np

BASE=Path(__file__).resolve().parent
COLORS={'cubic':'#395D99','dctcp':'#048474','hpcc':'#C65124'}
CC=tuple(COLORS)
SCENES=('fanin','burst','alltoall','hotspot','asymmetric')
DS=('WebSearch','FbHdp','AliStorage2019','GoogleRPC2008')
LABELS=('WebSearch','FbHdp','AliStorage','GoogleRPC')
HOPS=('#086788','#CC5416')
INK='#152636'
MUTED='#465A69'
plt.rcParams.update({'font.family':'DejaVu Sans','font.size':9.6,'text.color':INK,
                     'axes.labelcolor':MUTED,'axes.titlecolor':INK,'axes.spines.top':False,
                     'axes.spines.right':False,'axes.edgecolor':'#BBCCD3','xtick.color':MUTED,
                     'ytick.color':MUTED,'axes.axisbelow':True,'figure.facecolor':'white',
                     'savefig.facecolor':'white','svg.fonttype':'none','svg.hashsalt':'p630'})


def read(path):
    with path.open() as src:
        return list(csv.DictReader(src))


def title(fig,heading,note):
    fig.text(.06,.958,heading,fontsize=16,weight='bold',va='top')
    fig.text(.06,.90,note,fontsize=10.2,color=MUTED,va='top')


def save(fig,path):
    fig.savefig(path,dpi=185,metadata={'Software':'P4-101 / plot.py'})
    plt.close(fig)


def grid(ax):
    ax.grid(axis='y',lw=.7,color='#E5EBEF')
    ax.tick_params(length=3,labelsize=8.8)


def legend(fig,y=.861):
    handles=[Line2D([],[],color=COLORS[c],marker='o',lw=1.6,ms=5,label=c.upper()) for c in CC]
    fig.legend(handles=handles,loc='upper right',frameon=False,bbox_to_anchor=(.971,y),
               ncols=3,columnspacing=1.6,borderaxespad=0)


def overview(out,rows,scene,fields,name,heading,note):
    sub=[r for r in rows if r['scenario']==scene]
    fig,axes=plt.subplots(len(fields),2,figsize=(12.6,2.24*len(fields)+2.2),squeeze=False)
    fig.subplots_adjust(top=.778,bottom=.104,left=.091,right=.967,hspace=.39,wspace=.17)
    title(fig,heading+'   /   '+scene,note)
    legend(fig)
    for j,(field,label,scale) in enumerate(fields):
        for col,ax in enumerate(axes[j]):
            grid(ax)
            if j==0:
                ax.set_title('Bottleneck at hop %d'%(col+1),loc='left',fontsize=11,weight='bold')
            if col==0:
                ax.set_ylabel(label,fontsize=9.3)
            for i,ds in enumerate(DS):
                if i%2==0:
                    ax.axvspan(i-.49,i+.49,color='#F5F8FB',zorder=-5)
                for k,c in enumerate(CC):
                    vs=[float(r[field]) for r in sub if r['algorithm']==c and r['dataset']==ds
                        and r['bottleneck_hop']==str(col+1) and r[field]!='']
                    if not vs:
                        continue
                    x=i+(k-1)*.235
                    v=statistics.median(vs)
                    ax.vlines(x,min(vs),max(vs),color=COLORS[c],lw=1.35)
                    ax.scatter([x]*len(vs),vs,color=COLORS[c],s=10,alpha=.5,linewidths=0)
                    ax.scatter(x,v,s=33,color=COLORS[c],edgecolor='white',linewidth=.6,zorder=3)
            ax.set_xlim(-.52,3.52)
            ax.set_xticks(range(4),LABELS)
            if scale=='log':
                ax.set_yscale('log')
                ax.yaxis.set_major_formatter(FuncFormatter(lambda y,_:'%g'%y))
            elif scale=='symlog':
                ax.set_yscale('symlog',linthresh=.25)
                ax.set_ylim(bottom=0)
            else:
                ax.set_ylim(bottom=0)
        l0,h0=axes[j,0].get_ylim()
        l1,h1=axes[j,1].get_ylim()
        for ax in axes[j]:
            ax.set_ylim(min(l0,l1),max(h0,h1))
    fig.text(.06,.028,'P4-101   /   5 paired seeds per workload     •     dots show individual runs, large points show medians, lines cover min to max',
             fontsize=9,color=MUTED)
    save(fig,out/(name+'-'+scene+'.png'))


def fair(out,rows):
    records=[r for r in rows if r['scenario']=='fairness']
    if len(records)!=30:
        return
    fig,axes=plt.subplots(1,2,figsize=(12.6,5.6))
    fig.subplots_adjust(left=.073,right=.964,bottom=.224,top=.712,wspace=.17)
    title(fig,'Long-flow sharing on H3','Each dot is a 1–5 s common receive window. Lines span five repeats. Diamonds mark the medians.')
    legend(fig,.826)
    for j,ax in enumerate(axes):
        grid(ax)
        key=['common_gbps','jain'][j]
        ax.set_title(['A   Aggregate receive rate (Gbps)','B   Jain fairness index'][j],
                     loc='left',size=11,weight='bold',pad=12)
        for hop in (1,2):
            for k,c in enumerate(CC):
                vs=[float(r[key]) for r in records if r['algorithm']==c and
                    int(r['bottleneck_hop'])==hop]
                x=(hop-1)*4+k
                med=statistics.median(vs)
                ax.vlines(x,min(vs),max(vs),color=COLORS[c],lw=1.6)
                ax.scatter(x+np.linspace(-.12,.12,5),vs,s=22,alpha=.64,c=COLORS[c],lw=0)
                ax.scatter(x,med,marker='D',s=43,c=COLORS[c],edgecolor='white',lw=.8,zorder=3)
                ax.text(x,-.086,('%.3f' if not j else '%.4f')%med,ha='center',
                        transform=ax.get_xaxis_transform(),fontsize=9.5,color=COLORS[c],weight='bold')
        ax.axvline(3,color='#DAE4E9',lw=1)
        ax.set_xlim(-.75,6.75)
        ax.set_xticks([])
        for i in range(2):
            ax.text(1+4*i,-.182,'Bottleneck at hop %d'%(1+i),ha='center',
                    transform=ax.get_xaxis_transform(),size=10)
        if not j:
            ax.set_ylim(0,2.12)
            ax.axhline(2,color=MUTED,ls=':',lw=1.1)
        else:
            z=min(float(r['jain']) for r in records)
            ax.set_ylim(max(.49,min(.96,z-.03)),1.009)
    fig.text(.06,.046,'P4-101   /   two concurrent 1 GiB flows from H1 and H2 to H3     •     dashed reference at 2 Gbps',
             fontsize=9,color=MUTED)
    save(fig,out/'fairness.png')


def queue(out,src,rows):
    chosen={r['order']:r for r in rows if r['scenario']=='fanin' and r['dataset']=='WebSearch'
            and r['seed_or_repeat']=='11'}
    if len(chosen)!=6:
        return
    series=defaultdict(list)
    with gzip.open(src/'queues.csv.gz','rt') as f:
        for r in csv.DictReader(f):
            row=chosen.get(r['order'])
            if row and r['dst']=='3' and r['active']=='1':
                series[(row['algorithm'],int(row['bottleneck_hop']),int(r['hop']))].append(
                    (float(r['time_s']),int(r['q_cells'])))
    fig,axes=plt.subplots(3,2,figsize=(12.6,8.3),sharex=True,sharey=True)
    fig.subplots_adjust(top=.756,bottom=.112,left=.093,right=.965,hspace=.32,wspace=.11)
    title(fig,'Where does the queue build up?','WebSearch fan-in, seed 11. Both rows of hardware queues serve H3. The CE threshold applies to ECN-capable TCP.')
    handles=[Line2D([],[],color=color,label=label,lw=1.8) for color,label in
             zip(HOPS,('Hop 1  /  port 196','Hop 2  /  port 134'))]
    handles.append(Line2D([],[],color=MUTED,lw=1,ls='--',label='820 cells'))
    fig.legend(handles=handles,ncols=3,loc='upper right',frameon=False,bbox_to_anchor=(.974,.866))
    for j,c in enumerate(CC):
        for k in (1,2):
            ax=axes[j,k-1]
            grid(ax)
            if not j:
                ax.set_title('Bottleneck at hop %d'%k,loc='left',size=11,weight='bold')
            if k==1:
                ax.set_ylabel(c.upper()+'\nqueue (cells)')
            if j==2:
                ax.set_xlabel('Seconds from scheduled start')
            ax.set_yscale('symlog',linthresh=10)
            ax.set_ylim(-1,44000)
            ax.set_yticks([0,10,100,1000,10000],['0','10','100','1k','10k'])
            ax.axhline(820,color=MUTED,lw=.95,ls='--',alpha=.8)
            for hop in (1,2):
                x,y=zip(*series[(c,k,hop)])
                ax.plot(x,y,marker='.',ms=2.3,color=HOPS[hop-1],lw=1.1)
    fig.text(.06,.032,'P4-101   /   BFRT snapshots, nominal interval 40 ms     •     linear below 10 cells, log above     •     gaps after completion are left blank',
             fontsize=9,color=MUTED)
    save(fig,out/'queue-timeseries.png')


def swap(out,src):
    if not (src/'swap.csv').exists():
        return
    rows=read(src/'swap.csv')
    if len(rows)!=300:
        return
    fig,axes=plt.subplots(1,3,figsize=(13.6,7.8))
    fig.subplots_adjust(top=.75,bottom=.115,left=.184,right=.968,wspace=.16)
    title(fig,'Tail latency when the bottleneck moves',
          'Same workload and seed. Each point is the median of five paired p99 ratios. The lines show the full range.')
    maximum=max(abs(np.log2(float(r['p99_second_over_first']))) for r in rows)
    lim=max(1,int(np.ceil(maximum)))
    ticks=np.arange(-(lim//2)*2,(lim//2)*2+1,2 if lim<7 else 4)
    if 0 not in ticks:
        ticks=np.arange(-(lim//4)*4,(lim//4)*4+1,4)
    for j,c in enumerate(CC):
        ax=axes[j]
        ax.set_title(c.upper(),loc='left',color=COLORS[c],fontsize=11,weight='bold')
        ax.axvline(0,color=INK,lw=.9,ls=':')
        ax.set_xlim(-lim-.3,lim+.3)
        ax.set_ylim(19.6,-.6)
        ax.set_xticks(ticks,[('1' if not v else ('1/%d'%2**int(-v) if v<0 else '%d'%2**int(v))) for v in ticks])
        ax.set_xlabel('p99 at hop 2 / p99 at hop 1')
        ax.tick_params(axis='y',length=0,pad=6,labelsize=9)
        ax.set_yticks(range(20),[s+'  /  '+d for s in SCENES for d in LABELS] if not j else ['']*20)
        for i,scene in enumerate(SCENES):
            if i%2==0:
                ax.axhspan(4*i-.5,4*i+3.5,color='#F3F7FA',zorder=-5)
            for k,ds in enumerate(DS):
                vals=[float(r['p99_second_over_first']) for r in rows
                      if r['scenario']==scene and r['dataset']==ds and r['algorithm']==c]
                y=4*i+k
                ax.hlines(y,np.log2(min(vals)),np.log2(max(vals)),lw=1.25,color=COLORS[c])
                ax.scatter(np.log2(statistics.median(vals)),y,s=32,color=COLORS[c],zorder=4,
                           linewidth=.6,edgecolor='white')
    fig.text(.06,.824,'Left of 1 means lower p99 at hop 2. Right of 1 means higher p99 at hop 2.',size=9.5,color=MUTED)
    fig.text(.06,.022,'P4-101   /   100 matched comparisons per implementation     •     logarithmic ratio scale',fontsize=9,color=MUTED)
    save(fig,out/'swap.png')


def destinations(out,src,rows):
    chosen={r['order']:r for r in rows if r['scenario'] in ('alltoall','hotspot') and
            r['bottleneck_hop']=='1' and r['dataset']=='WebSearch' and r['seed_or_repeat']=='11'}
    if len(chosen)!=6:
        return
    series=defaultdict(list)
    with gzip.open(src/'queues.csv.gz','rt') as f:
        for r in csv.DictReader(f):
            row=chosen.get(r['order'])
            if row and r['hop']=='2' and r['interval_s'] and float(r['time_s'])>0:
                t,dt=float(r['time_s']),float(r['interval_s'])
                if r['active']=='1':
                    series[row['scenario'],row['algorithm'],int(r['dst'])].append(
                        (t-dt/2,int(r['delta_bytes'])*8e-9/dt))
    fig,axes=plt.subplots(3,2,figsize=(12.6,8.2),sharex='col',sharey=True)
    fig.subplots_adjust(top=.76,bottom=.117,left=.093,right=.965,hspace=.28,wspace=.13)
    title(fig,'Traffic by destination','WebSearch, seed 11. Hop 1 is shaped at 2 Gbps per destination. Time scales differ across the columns.')
    colors=('#4858A3','#007F72','#D85C1E')
    handles=[Line2D([],[],color=color,label='H%d  /  port %d'%(h,h+131),lw=1.8)
             for h,color in enumerate(colors,1)]
    fig.legend(handles=handles,ncols=3,loc='upper right',frameon=False,bbox_to_anchor=(.974,.858))
    for j,c in enumerate(CC):
        for k,scene in enumerate(('alltoall','hotspot')):
            ax=axes[j,k]
            grid(ax)
            if not j:
                ax.set_title(['All-to-all','Moving hotspot'][k],loc='left',weight='bold',size=11)
            if not k:
                ax.set_ylabel(c.upper()+'\\nEgress (Gbps)')
            if j==2:
                ax.set_xlabel('Seconds from scheduled start')
            if k:
                for t in (2,4):
                    ax.axvline(t,color=MUTED,ls=':',lw=.8)
            for h in (1,2,3):
                x,y=zip(*series[scene,c,h])
                ax.plot(x,y,color=colors[h-1],lw=1.45,marker='.',ms=2.6)
            ax.set_ylim(bottom=0)
            ax.set_xlim(left=0)
    fig.text(.06,.028,'P4-101   /   interval rates from second-hop byte counters     •     includes ACKs and headers     •     dotted lines at 2 s and 4 s',
             fontsize=9,color=MUTED)
    save(fig,out/'destinations.png')


def main(src,out):
    rows=read(src/'rounds.csv')
    out.mkdir(exist_ok=True,parents=True)
    for scene in SCENES:
        if sum(r['scenario']==scene for r in rows)!=120:
            continue
        overview(out,rows,scene,[('fct_p%d_ms'%p,'p%d FCT (ms)'%p,'log') for p in (50,95,99)],
                 'fct','Flow completion time',
                 '300 sampled flows per run. TCP includes connection setup. Vertical axes are logarithmic.')
        overview(out,rows,scene,[('goodput_gbps','Goodput (Gbps)','linear'),
                 ('egress_gbps','Egress (Gbps)','linear')],'rates','Delivered payload and switch traffic',
                 'Goodput uses the flow span. Egress includes headers and ACKs over the enclosing BFRT sample interval.')
        overview(out,rows,scene,[('affected_pct','Affected flows (%)','linear'),
                 ('retry_pct','Retry bytes (%)','symlog'),
                 ('retx_per_gib','Events per GiB','symlog')],'recovery','Retransmission exposure',
                 'Run totals include background flows. Event units differ by transport. The last two rows use a symmetric log scale.')
    fair(out,rows)
    queue(out,src,rows)
    swap(out,src)
    destinations(out,src,rows)
    print('figures',len(list(out.glob('*.png'))))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--src',type=Path,default=BASE/'analysis')
    p.add_argument('--out',type=Path,default=BASE/'figures')
    args=p.parse_args()
    main(args.src,args.out)
