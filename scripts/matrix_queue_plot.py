import json,csv,sys
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
root=Path(sys.argv[1]);runs=list(csv.DictReader((root/'runs.csv').open()));series={}
for profile in ['symmetric','asymmetric']:
 compact=[]
 with (root/('matrix-'+profile)/'series.jsonl').open() as f:
  for line in f:
   r=json.loads(line);q={z['key']['pg_queue']['value']:z['data']['usage_cells'] for z in r['queues']};compact.append((r['time_epoch'],[sum(q[j] for j in range(i,i+8)) for i in [0,8,16]]))
 series[profile]=compact
fig,axs=plt.subplots(5,2,figsize=(12,12),layout='constrained');scenarios=['fanin','alltoall','hotspot','burst','asymmetric'];colors=['#4267a3','#d68c34','#428e6a']
for i,scenario in enumerate(scenarios):
 for j,alg in enumerate(['cubic','dctcp']):
  run=next(r for r in runs if r['scenario']==scenario and r['dataset']=='WebSearch' and r['seed']=='11' and r['algorithm']==alg);start=float(run['start_epoch']);end=float(run['end_epoch']);data=[r for r in series['asymmetric' if scenario=='asymmetric' else 'symmetric'] if start-.15<=r[0]<=end+.2];ax=axs[i,j]
  for k in range(3):ax.plot([r[0]-start for r in data],[r[1][k]*80/1024 for r in data],'.-',lw=1,ms=3,color=colors[k],label=f'Q{k+1}')
  ax.axhline(820*80/1024,color='gray',ls='--',lw=.8,label='CE threshold');ax.set_title(scenario+' / '+alg);ax.set_xlabel('Seconds from first flow start');ax.set_ylabel('Sampled queue (KiB)');ax.grid(alpha=.2)
for pair in axs:
 top=max(ax.get_ylim()[1] for ax in pair)
 for ax in pair:ax.set_ylim(-.03*top,top)
axs[0,0].legend(fontsize=8);fig.suptitle('WebSearch, seed 11: 100 ms queue samples (not instantaneous peaks)',fontsize=13);fig.savefig(root/'queue-samples.png',dpi=150);plt.close(fig)
