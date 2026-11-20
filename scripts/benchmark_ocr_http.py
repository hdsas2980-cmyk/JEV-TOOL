"""Local HTTP OCR acceptance. Truth stays in the evaluator, never in requests."""
import argparse
import base64
from io import BytesIO
import json
from pathlib import Path
import re
import statistics
import time

import httpx
from PIL import Image

parser=argparse.ArgumentParser()
parser.add_argument('--root',type=Path,required=True,help='Actual running service root; read key privately from its env')
parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args()
workspace=Path(__file__).resolve().parents[1]
env=(args.root/'jev.env').read_text(encoding='utf-8-sig')
key=re.search(r'^JEV_API_KEY=(.+)$',env,re.M).group(1).strip().strip('"')
base='http://127.0.0.1:8766'
s=httpx.Client(timeout=120)
r=s.post(base+'/v1/auth/tokens',headers={'JEV-API-KEY':key});r.raise_for_status()
s.headers['Authorization']='Bearer '+r.json()['access_token']
items=s.get(base+'/v1/ocr/templates').json()['items']
tids={x['kind']:x['id'] for x in items if x['kind'] in {'identity','card'}}
truth=json.loads((workspace/'样本/ground-truth.local.json').read_text(encoding='utf-8-sig'))
rows=[];crops=[];outdir=workspace/'artifacts/normalized-image-evidence';outdir.mkdir(exist_ok=True)
for p in sorted((workspace/'样本').iterdir()):
    if p.suffix.lower() not in {'.jpg','.png'}:
        continue
    kind='card' if p.name.startswith('C-') else 'identity'
    payload=p.read_bytes();mime='image/jpeg' if p.suffix=='.jpg' else 'image/png'
    start=time.perf_counter()
    # Neutral upload name: the labelled filename is never sent to recognition.
    r=s.post(base+'/v1/ocr/recognitions',data={'template_id':tids[kind],'reveal_sensitive':'true'},files={'image':('sample'+p.suffix,payload,mime)})
    r.raise_for_status();d=r.json();elapsed=round((time.perf_counter()-start)*1000,2)
    expected={'card_number':re.sub(r'\D','',p.stem.split('-',2)[2])} if kind=='card' else truth.get(p.name,{})
    matches={k:d['fields'].get(k,{}).get('value')==v for k,v in expected.items() if v is not None}
    rows.append({'file':p.name,'kind':kind,'expected':expected,'fields':d['fields'],'match':bool(matches) and all(matches.values()),'field_matches':matches,'total_ms':elapsed,'processing':d['processing'],'warnings':d['warnings']})
    print(p.name.split('-')[:2],rows[-1]['match'],elapsed,flush=True)
    start=time.perf_counter()
    crop=s.post(base+'/v1/ocr/images/normalize',data={'template_id':tids[kind],'print_mode':'true'},files={'image':('sample'+p.suffix,payload,mime)})
    entry={'file':p.name,'http_status':crop.status_code,'elapsed_ms':round((time.perf_counter()-start)*1000,2)}
    if crop.status_code==200:
        info=crop.json()['image'];image=base64.b64decode(info.pop('data_base64'));assert Image.open(BytesIO(image)).size==(1011,638)
        entry.update(info)
        (outdir/('-'.join(p.stem.split('-')[:2])+'-print.jpg')).write_bytes(image)
    else:
        entry['detail']=crop.json()
    crops.append(entry)
summary={}
for kind in ['card','identity']:
    rs=[r for r in rows if r['kind']==kind];times=[r['total_ms'] for r in rs]
    summary[kind]={'samples':len(rs),'matches':sum(r['match'] for r in rs),'accuracy':sum(r['match'] for r in rs)/len(rs),'mean_ms':round(statistics.mean(times),2),'p50_ms':round(statistics.median(times),2),'max_ms':max(times),'field_matches':sum(sum(r['field_matches'].values()) for r in rs),'field_total':sum(len(r['field_matches']) for r in rs)}
summary['normalization']={'total':len(crops),'automatic_success':sum(r['http_status']==200 for r in crops),'mean_ms':round(statistics.mean(r['elapsed_ms'] for r in crops),2),'max_ms':max(r['elapsed_ms'] for r in crops),'identity_success':sum(r['http_status']==200 and not r['file'].startswith('C-') for r in crops),'physical_cards_success':sum(r['http_status']==200 and r['file'].startswith('C-') for r in crops)}
args.output.write_text(json.dumps({'package':str(args.root),'rows':rows,'crops':crops,'summary':summary},ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(summary,ensure_ascii=False))
