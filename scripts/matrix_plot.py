import csv,sys
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
root=Path(sys.argv[1]);rows=list(csv.DictReader((root/'summary.csv').open()));scenarios=['fanin','alltoall','hotspot','burst','asymmetric'];datasets=['WebSearch','FbHdp','AliStorage2019','GoogleRPC2008'];labels=['Fan-in','All-to-all','Rotating hotspot','Burst + background','Asymmetric outputs'];d={(r['scenario'],r['dataset'],r['algorithm']):r for r in rows}
fig,axs=plt.subplots(2,3,figsize=(13,7.5),layout='constrained')
for ax,sc,label in zip(axs.flat,scenarios,labels):
 x=np.arange(4);c=[float(d[sc,ds,'cubic']['fct_p99_ms']) for ds in datasets];dc=[float(d[sc,ds,'dctcp']['fct_p99_ms']) for ds in datasets]
 ax.bar(x-.18,c,.36,label='CUBIC',color='#507da7');ax.bar(x+.18,dc,.36,label='DCTCP',color='#e39845');ax.set_yscale('log');ax.set_ylim(bottom=min(c+dc)*.65,top=max(c+dc)*1.6);ax.set_xticks(x,['WebSearch','FB Hadoop','AliStorage','GoogleRPC'],rotation=22);ax.set_ylabel('CDF-flow FCT p99 (ms; log scale)');ax.set_title(label);ax.grid(axis='y',alpha=.2)
 for i,(v,w) in enumerate(zip(c,dc)):ax.text(i,max(v,w)*1.1,f'{w/v:.2f}x',ha='center',fontsize=9)
axs.flat[-1].axis('off');axs.flat[-1].text(0,.85,'DCTCP / CUBIC p99 ratios above bars\n\n5 paired seeds, 300 CDF flows per run\n2 Gbit/s symmetric outputs\n1 / 1.5 / 2 Gbit/s asymmetric outputs\nFixed burst-background flows excluded\n\nFCT includes TCP connect and full-receipt ACK\nFinite-batch results, not steady-state throughput',va='top',fontsize=11);axs.flat[0].legend();fig.savefig(root/'fct-p99.png',dpi=180);fig.savefig(root/'fct-p99.pdf');plt.close(fig)
fig,axs=plt.subplots(1,2,figsize=(11,4.2),layout='constrained')
for ax,key,title in zip(axs,['fct_p99_ms','retrans'],['DCTCP / CUBIC FCT p99','DCTCP / CUBIC retransmissions']):
 m=np.array([[float(d[sc,ds,'dctcp'][key])/max(float(d[sc,ds,'cubic'][key]),1e-12) for ds in datasets] for sc in scenarios]);im=ax.imshow(np.log2(np.clip(m,.01,100)),cmap='RdBu_r',vmin=-3,vmax=3)
 ax.set_xticks(range(4),['WebSearch','FB Hadoop','AliStorage','GoogleRPC'],rotation=20);ax.set_yticks(range(5),labels);ax.set_title(title)
 for i in range(5):
  for j in range(4):
   cv=float(d[scenarios[i],datasets[j],'cubic'][key]);dv=float(d[scenarios[i],datasets[j],'dctcp'][key]);text='0 / 0' if cv==dv==0 else (f'{dv:.0f} / 0' if cv==0 else f'{m[i,j]:.2f}')
   ax.text(j,i,text,ha='center',va='center',fontsize=9,color='black')
fig.savefig(root/'paired-ratios.png',dpi=180);plt.close(fig)
