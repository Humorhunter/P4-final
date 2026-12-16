"""Copy only allowlisted switch evidence and check the offline deliverables."""
import argparse
from collections import Counter
import csv
from pathlib import Path
import json
import re
import shutil

from audit import BASE,check,sha,plan_rows

EVIDENCE=('compile.txt','hosts-deploy.log','session1-window.log','precheck.json','full1.log',
          'session1/before.json','session1/after.json','session1/first.json',
          'session1/binaries.json','session1/initial.json','session1/end.json')


def copy_proof():
    run=BASE/'runs'
    dest=BASE/'evidence'
    dest.mkdir(exist_ok=True)
    for f in list(run.glob('session1/preflight-*.json'))+list(run.glob('retry*.log'))+[run/n for n in EVIDENCE]:
        if f.name=='compile.txt':
            (dest/f.name).write_bytes(f.read_bytes().rstrip(b'\n')+b'\n')
        else:
            shutil.copyfile(f,dest/f.name)


def verify():
    p=BASE/'evidence'
    check(sha(p/'before.json')==sha(p/'after.json')==sha(p/'precheck.json'),'switch restore')
    ping=list(csv.DictReader((p/'restore-ping.csv').open()))
    check({(r['source'],r['destination']) for r in ping}==
          {('H%d'%i,'H%d'%j) for i in (1,2,3) for j in (1,2,3) if i!=j},'restore paths')
    check(len(ping)==6 and all(r['sent']==r['received']=='2' and
          r['ttl_seq1']==r['ttl_seq2']=='63' for r in ping),'restored ping')
    log=(p/'session1-window.log').read_text()
    check('EXPERIMENT_READY' in log and 'BASELINE_RESTORED' in log,'window')
    preflights=list(p.glob('preflight-*.json'))
    check(preflights,'no paths')
    for file in preflights:
        hosts=json.loads(file.read_text())
        for i in range(1,4):
            row=hosts[str(i)]
            check(row['info']['plan']==sha(BASE/'planned-rounds.csv'),'host plan')
            for j in range(1,4):
                if i!=j:
                    check(row['to%d'%j]['out'].count('ttl=62')==2,'two passes')
    rows=list(csv.DictReader((BASE/'analysis/rounds.csv').open()))
    plans=plan_rows()
    history='\n'.join(f.read_text() for f in [p/'full1.log']+sorted(p.glob('retry*.log')))
    checked=re.findall(r'^OK (r\d+-\d+) (\d+) (\d+) (\d+)$',history,re.M)
    failed=re.findall(r'^FAIL (r\d+-\d+) ',history,re.M)
    rejected=[r['job'] for r in csv.DictReader((BASE/'analysis/failures.csv').open())]
    check(sorted(rejected)==sorted(failed),'failure register')
    check(len(checked)==len(rows)==len(plans),'log count')
    by_job={r['job']:r for r in rows}
    for job,n,b,samples in checked:
        r=by_job[job]
        check((n,b,samples)==(r['flows'],r['bytes'],r['samples']),'run evidence',job)
    totals=Counter(r['algorithm'] for r in rows)
    check(sorted(totals.values())==[210]*3,'CC matrix')
    for name,n in {'ports':1890,'matched':210,'by_workload':126,'swap':300}.items():
        with (BASE/'analysis'/(name+'.csv')).open() as f:
            check(sum(1 for _ in csv.DictReader(f))==n,'CSV coverage',name)
    check(len(list((BASE/'figures').glob('*.png')))==19,'figure count')
    check(len(list(csv.DictReader((BASE/'wire/packet-pairs.csv').open())))==96,'wire')
    for path in BASE.glob('*.md'):
        for item in re.findall(r'\]\(([^)]+)\)',path.read_text()):
            if item.startswith(('http://','https://','#')):
                continue
            check((BASE/item.split('#')[0]).exists(),path.name,item)
    print('validated switch state, logs, summaries, figures, packet pairs, Markdown links')


def manifest():
    lines=[]
    for path in sorted(BASE.rglob('*')):
        rel=path.relative_to(BASE)
        if rel.parts[0] in ('inbox','runs','.build','__pycache__','SHA256SUMS') or not path.is_file():
            continue
        if path.name=='.DS_Store' or path.suffix=='.pyc':
            continue
        check(path.stat().st_size<95*1024**2,'oversize',path)
        lines.append(sha(path)+'  '+rel.as_posix())
    (BASE/'SHA256SUMS').write_text('\n'.join(lines)+'\n')
    print(len(lines),'file hashes')


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--copy-proof',action='store_true')
    p.add_argument('--manifest',action='store_true')
    a=p.parse_args()
    if a.copy_proof:
        copy_proof()
    verify()
    if a.manifest:
        manifest()
