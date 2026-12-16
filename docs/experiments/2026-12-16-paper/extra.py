"""Additional paired long-flow experiment. Leave the original 630 rows byte-for-byte intact."""
import csv
import hashlib
from pathlib import Path
import random

def rows():
    p=Path("plans/crossing-three.tsv")
    flows="1 1 3 1073741824 0.000000\n2 1 2 1073741824 0.000000\n3 2 3 1073741824 0.000000\n"
    sha=hashlib.sha256(flows.encode()).hexdigest()
    if not p.exists(): p.write_text(flows)
    assert p.read_text()==flows
    table=[]
    for repeat in range(1,6):
        cc=['cubic','dctcp','hpcc']
        random.Random(1780+repeat).shuffle(cc)
        for alg in cc:
            table.append(dict(order=str(631+len(table)),phase='cross',scenario='crossing',
                 dataset='three-long',seed_or_repeat=str(repeat),bottleneck_hop='both',
                 algorithm=alg,flows='3',source=str(p),sha256=sha,status='planned'))
    return table

if __name__=='__main__':
    table=rows()
    with Path("crossing.csv").open("w") as f:
        w=csv.DictWriter(f,list(table[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(table)
