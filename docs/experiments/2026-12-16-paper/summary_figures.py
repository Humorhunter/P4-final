"""Publication figures from the hardware campaign. No plotting of pilot results."""
import argparse
from pathlib import Path
from statistics import median
from collections import defaultdict
import numpy as np
from plot import BASE, read, plt, COLORS, CC, INK, MUTED, save
from matplotlib.lines import Line2D
from matplotlib.ticker import FuncFormatter

def page(heading,subtitle,ny,nx,width=12.7,height=7.3):
    fig,ax=plt.subplots(ny,nx,figsize=(width,height),squeeze=False)
    fig.subplots_adjust(left=.10,right=.963,top=.77,bottom=.15,wspace=.32,hspace=.68)
    fig.text(.055,.935,heading,size=19,weight='bold',va='top')
    fig.text(.055,.865,subtitle,size=10.5,color=MUTED,va='top')
    fig.legend(handles=[Line2D([],[],label=c.upper(),color=COLORS[c],lw=0,marker='o',markersize=8)
        for c in CC],ncol=3,bbox_to_anchor=(.967,.939),frameon=False,loc='upper right',
        columnspacing=1.2,handletextpad=.18,fontsize=10)
    for a in ax.flat:
        a.grid(axis='y',color='#E5E9EF',linewidth=.8)
        a.tick_params(axis='both',length=0,pad=6)
    return fig,list(ax.flat)

def mixed(src,out):
    rows=read(src/'rollup.csv')
    vals={r['algorithm']:r for r in rows if r['scene']=='mixed'}
    n=int(vals['hpcc']['n'])
    fig,axes=page('End-to-end performance',
        f'{n} matched conditions per transport  /  P4-101  /  two logical hops  /  identical traffic manifests',2,3)
    for a,(key,title,unit) in zip(axes,[
        ('fct_p50_ms','Median flow time','ms'),('fct_p99_ms','Tail flow time, p99','ms'),
        ('goodput_gbps','Payload goodput','Gbps'),('median_peak_cells','Sampled queue peak','cells'),
        ('affected_pct','Flows with a retransmission','%'),('retry_pct','Retransmitted bytes / payload','%')]):
        a.set_title(title,fontsize=11,loc='left',weight='bold',pad=12)
        y=[float(vals[c][key]) for c in CC]
        a.bar(range(3),y,color=list(COLORS.values()),width=.61)
        a.set_xticks(range(3),[c.upper() for c in CC],fontsize=9)
        a.set_ylabel(unit)
        a.set_ylim(0,max(y)*1.32 if max(y) else 1)
        for i,v in enumerate(y):
            a.annotate(f'{v:,.0f}' if unit=='cells' else f'{v:.3g}',(i,v),xytext=(0,5),
                textcoords='offset points',ha='center',size=10.3,weight='bold',color=COLORS[CC[i]])
    fig.text(.055,.046,'FCT, goodput and sampled peak are medians across runs. Recovery percentages pool counts. TCP includes connection setup.',
             size=9.4,color=MUTED)
    save(fig,out/'summary.png')

def paired(src,out):
    selected=('fanin','burst','alltoall','hotspot','asymmetric')
    names=['Fan-in','Burst','All-to-all','Moving hotspot','Asymmetric']
    rows=read(src/'matched.csv')
    fig,axes=page('HPCC and DCTCP by workload',
        'Paired HPCC / DCTCP ratios on a log scale. Each dot is one condition. The horizontal line spans the middle 50%.',1,2,height=5.9)
    fig.legends.clear()
    fig.subplots_adjust(left=.15,bottom=.18,top=.69,wspace=.16)
    for col,(ax,metric,header) in enumerate(zip(axes,['fct_p99_ms','goodput_gbps'],
            ['p99 flow time    /    lower is better','Payload goodput    /    higher is better'])):
        ax.set_title(header,loc='left',fontsize=11.5,weight='bold',pad=15)
        ax.axvline(1,ls='--',lw=1,color=MUTED)
        ax.set_xscale('log')
        ax.set_yticks(np.arange(5),names if not col else ['']*5)
        ax.set_ylim(4.5,-.5)
        ax.grid(False)
        for i,scene in enumerate(selected):
            v=sorted(float(r['hpcc_'+metric])/float(r['dctcp_'+metric]) for r in rows if r['scenario']==scene)
            if not v:continue
            ax.axhline(i,lw=1,color='#EBEFF3',zorder=-2)
            rng=np.random.default_rng(i+10)
            ax.scatter(v,i+rng.uniform(-.145,.145,len(v)),s=19,color=COLORS['hpcc'],
                       alpha=.36,edgecolor='none')
            a,b=np.quantile(v,[.25,.75])
            ax.hlines(i,a,b,lw=3,color=INK)
            ax.scatter([median(v)],[i],s=58,color=INK,edgecolor='white',linewidth=.7,zorder=4)
        ax.xaxis.set_major_formatter(FuncFormatter(lambda x,_:f'{x:g}×'))
        a,b=ax.get_xlim()
        vals=[2.**k for k in range(-9,10) if a<=2.**k<=b]
        if len(vals)<3:vals=[x for x in (.5,.67,.8,1,1.2,1.5,2) if a<=x<=b]
        if len(vals)>8:vals=vals[::2]
        ax.set_xticks(vals)
        ax.tick_params(which='minor',bottom=False,labelbottom=False)
    fig.text(.055,.048,'The reference line is parity. Each row includes four distributions, five seeds and both bottleneck placements.',
             size=9.2,color=MUTED)
    save(fig,out/'matched-ratios.png')

def crossing(src,out):
    rows=[r for r in read(src/'steady.csv') if r['scenario']=='crossing']
    if not rows:return
    assert len(rows)==15
    fig,axes=page('Two bottlenecks, three flows',
        'Application rates during seconds 1 to 5. The through flow shares one constrained queue with each of the other two flows.',
        1,2,height=5.9)
    fig.subplots_adjust(left=.074,wspace=.23,bottom=.21,top=.685)
    for col,(ax,keys,labels,heading) in enumerate([
        (axes[0],['through_gbps','first_only_gbps','second_only_gbps'],
         ['H1 to H3\nBoth','H1 to H2\nFirst only','H2 to H3\nSecond only'],'Application goodput per flow (Mbps)'),
        (axes[1],['hop1_utilization','hop2_utilization'],['First queue\n196 / 0','Second queue\n134 / 16'],
            'Queue output / configured capacity (%)')]):
        ax.set_title(heading,loc='left',fontsize=11.5,weight='bold',pad=12)
        for j,key in enumerate(keys):
            for k,c in enumerate(CC):
                v=[float(r[key])*(100 if col else 1000) for r in rows if r['algorithm']==c]
                x=j+(k-1)*.215
                ax.vlines(x,min(v),max(v),color=COLORS[c],lw=1.7)
                ax.scatter([x]*len(v),v,c=COLORS[c],s=20,alpha=.45,edgecolor='none')
                ax.scatter(x,median(v),s=65,c=COLORS[c],edgecolor='white',zorder=3)
        ax.set_xticks(range(len(keys)),labels)
        ax.set_xlim(-.45,len(keys)-.55)
        if col:ax.axhline(100,ls='--',lw=.9,color=MUTED)
        else:ax.set_ylim(bottom=0)
    fig.text(.055,.05,'Five runs per implementation. Ranges show min to max and large dots show medians. Switch counters include packet headers.',
             size=9.2,color=MUTED)
    save(fig,out/'crossing.png')

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--src',type=Path,default=BASE/'analysis')
    p.add_argument('--out',type=Path,default=BASE/'figures')
    p.add_argument('--preview',action='store_true')
    a=p.parse_args()
    a.out.mkdir(exist_ok=True,parents=True)
    mixed(a.src,a.out)
    if not a.preview:
        paired(a.src,a.out)
        crossing(a.src,a.out)
