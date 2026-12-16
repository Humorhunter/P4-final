"""Plot matched results only. Requires matplotlib, standard Python and no SDE."""
from pathlib import Path
from statistics import median
import csv
import argparse
from analyze import add_stage_options, suffix
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter
from matplotlib.lines import Line2D

HERE=Path(__file__).resolve().parent
COLORS={'legacy':'#576377','fast':'#007975','dctcp':'#305CA8','spin':'#BB5314','queue':'#744090'}
NAMES={'legacy':'Original HPCC','fast':'Batched HPCC','dctcp':'Linux DCTCP',
       'spin':'50 us spin','queue':'RX thread'}
INK='#1B293B'
plt.rcParams.update({'font.size':10,'text.color':INK,'axes.labelcolor':INK,'axes.edgecolor':'#BBC5CE',
                     'xtick.color':'#465769','ytick.color':'#465769','font.family':'DejaVu Sans',
                     'axes.spines.top':False,'axes.spines.right':False,'figure.facecolor':'white'})


def head(fig,title,sub,variants):
    fig.text(.06,.951,title,size=17,weight='bold')
    fig.text(.06,.906,sub,size=10,color='#465769')
    handles=[Line2D([],[],marker='o',linewidth=0,color=COLORS[v],label=NAMES[v]) for v in variants]
    fig.legend(handles=handles,ncol=3,frameon=False,loc='upper left',bbox_to_anchor=(.045,.883),
               columnspacing=1.9,handletextpad=.15)


def finish(fig,path,foot):
    fig.text(.06,.022,foot,fontsize=9,color='#465769')
    fig.savefig(path,dpi=165,facecolor='white')
    plt.close(fig)


def longplot(rows,vs,path):
    long=[r for r in rows if r['scenario']=='fairness']
    lookup={(r['seed_or_repeat'],r['bottleneck_hop'],r['variant']):r for r in long}
    groups=sorted({k[:2] for k in lookup if all((*k[:2],v) in lookup for v in vs)},key=lambda z:(z[1],z[0]))
    if not groups:
        return
    fig,axs=plt.subplots(2,2,figsize=(11.5,7.9))
    fig.subplots_adjust(left=.08,right=.97,top=.767,bottom=.111,hspace=.55,wspace=.25)
    head(fig,'Two sustained transfers to H3',f'{len(groups)} matched cases   /   2 x 1 GiB   /   H1 and H2 send concurrently   /   P4-101, two passes',vs)
    fields=[('common_gbps','Payload received  (Gbps)','%.3f'),
            ('common_cpu_s_per_gib','Process CPU  (s per GiB)','%.1f'),
            ('jain','Jain fairness','%.4f'),('udp_rcvbuf','UDP receive-buffer errors  (whole run)','%.0f')]
    for ax,(k,label,fmt) in zip(axs.flat,fields):
        xs=list(range(len(vs)))
        for seed,hop in groups:
            ys=[float(lookup[seed,hop,v][k]) for v in vs]
            ax.plot(xs,ys,color='#B3BFCA',lw=.95,zorder=1,alpha=.72)
            ax.scatter(xs,ys,c=[COLORS[v] for v in vs],s=22,alpha=.58,linewidths=0,zorder=2)
        for j,v in enumerate(vs):
            val=median(float(lookup[s,h,v][k]) for s,h in groups)
            ax.plot([j-.115,j+.115],[val,val],c=COLORS[v],lw=3,zorder=3)
            ax.annotate(fmt%val,(j,val),xytext=(13,0),textcoords='offset points',color=COLORS[v],
                        va='center',weight='bold',fontsize=9,zorder=5,
                        bbox=dict(facecolor='white',alpha=.85,lw=0,pad=1))
        ax.set_title(label,pad=10,weight='bold',loc='left',size=11)
        ax.set_xticks(xs,[NAMES[v] for v in vs],fontsize=9)
        ax.set_xlim(-.32,2.53)
        ax.margins(y=.15)
        ax.grid(axis='y',color='#E6EBEF')
        ax.set_axisbelow(True)
        if k=='jain':
            ax.ticklabel_format(axis='y',useOffset=False)
        if k=='udp_rcvbuf':
            ax.yaxis.set_major_formatter(FuncFormatter(lambda x,_:f'{x:,.0f}'))
    finish(fig,path,'Each line joins the same input and bottleneck. Bars show medians. Throughput, CPU and fairness use seconds 1 to 5. UDP counts cover the entire run.')


def workload(rows,vs,path):
    fig,axs=plt.subplots(2,2,figsize=(11.5,8.1))
    fig.subplots_adjust(left=.105,right=.98,top=.764,bottom=.115,hspace=.54,wspace=.35)
    ds=['WebSearch','FbHdp','AliStorage2019','GoogleRPC2008']
    labels=['WebSearch','FbHdp','AliStorage','GoogleRPC']
    head(fig,'Workload replay by input distribution','Four empirical size distributions   /   five scenarios   /   two bottleneck locations   /   five seeds',vs)
    fields=[('fct_p99_ms','Per-run p99 FCT  (ms, log scale)'),('goodput_gbps','Batch goodput  (Gbps)'),
            ('cpu_s','Total process CPU  (seconds)'),('retry_pct','Retransmitted bytes  (% of payload)')]
    for ax,(k,title) in zip(axs.flat,fields):
        for i,d in enumerate(ds):
            for j,v in enumerate(vs):
                a=sorted(float(r[k]) for r in rows if r['dataset']==d and r['variant']==v)
                if not a:
                    continue
                pos=i+(j-1)*.215
                if k=='retry_pct':
                    value=sum(int(r['retry_bytes']) for r in rows if r['dataset']==d and r['variant']==v)
                    size=sum(int(r['bytes']) for r in rows if r['dataset']==d and r['variant']==v)
                    ax.barh(pos,100*value/size,.162,color=COLORS[v],alpha=.94)
                else:
                    n=len(a)-1
                    ax.plot([a[round(n*.25)],a[round(n*.75)]],[pos,pos],lw=2,color=COLORS[v])
                    ax.scatter(median(a),pos,color=COLORS[v],s=32,zorder=4)
        ax.set_yticks(range(len(ds)),labels,fontsize=9)
        ax.set_ylim(3.52,-.52)
        ax.set_title(title,pad=10,loc='left',weight='bold',size=11)
        if k=='fct_p99_ms':
            ax.set_xscale('log')
            ax.xaxis.set_major_formatter(FuncFormatter(lambda x,_:f'{x:g}'))
        else:
            ax.set_xlim(left=0)
        ax.grid(axis='x',color='#E6EBEF')
        ax.set_axisbelow(True)
    finish(fig,path,'Dots and lines show medians and interquartile ranges. Bars use total bytes. Whole-process CPU includes idle time. p99 uses 300 CDF flows per run.')


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--folder',type=Path)
    p.add_argument('--out',type=Path,default=HERE/'figures')
    add_stage_options(p)
    a=p.parse_args()
    vs=['fast','spin','queue'] if a.receive else ['legacy','queue' if a.validation else 'fast','dctcp']
    a.out.mkdir(exist_ok=True,parents=True)
    root=a.folder or HERE/('analysis'+suffix(a))
    with (root/'rounds.csv').open() as inp:
        rows=list(csv.DictReader(inp))
    name='validation' if a.validation else 'receive' if a.receive else 'primary'
    longplot(rows,vs,a.out/(name+'-long.png'))
    workload(rows,vs,a.out/(name+'-workload.png'))


if __name__=='__main__':
    main()
