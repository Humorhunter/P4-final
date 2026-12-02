import json
from pathlib import Path
for path in Path(__import__('sys').argv[1] if len(__import__('sys').argv)>1 else 'plans').glob('burst-*.json'):
 p=json.loads(path.read_text());assert len(p['flows'])==300
 p['flows'] += [{'id':300+i,'src':h,'dst':'h3','bytes':16777216,'offset':.35,'phase':0,'kind':'long-background'} for i,h in enumerate(['h1','h2'])]
 p['background_note']='Two fixed 16MiB TCP flows start at 0.35s; 60 sampled flows start at 0.4s. Exclude fixed background from CDF FCT statistics.'
 path.write_text(json.dumps(p,separators=(',',':')))
print('20 unstarted burst plans now include explicit overlapping background')
