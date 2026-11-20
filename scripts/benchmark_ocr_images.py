"""Private local benchmark. Filename truth is compared AFTER inference only."""
import argparse
import json
from pathlib import Path
import re
import statistics
import time

from jev_workspace.core.services.recognition import RecognitionService
from jev_workspace.core.api.schemas import to_response
from jev_workspace.management import _apply_ocr_template_rules, _default_ocr_rules

parser = argparse.ArgumentParser()
parser.add_argument('--output', required=True)
parser.add_argument('--cards-only', action='store_true')
args = parser.parse_args()
root = Path(__file__).resolve().parents[1]
service = RecognitionService()
service.warm_up()
truth = json.loads((root/'样本/ground-truth.local.json').read_text(encoding='utf-8-sig'))
rows = []
for p in sorted((root/'样本').iterdir()):
    if p.suffix.lower() not in {'.jpg','.png'}:
        continue
    card = p.name.startswith('C-')
    if args.cards_only and not card:
        continue
    kind = 'card' if card else 'identity'
    started = time.perf_counter()
    result = service.recognize(p.read_bytes(), recognition_kind=kind)
    response = _apply_ocr_template_rules(to_response(result,reveal_sensitive=True).model_dump(mode='json'), {'id':'benchmark','kind':kind,'rules':_default_ocr_rules(kind)})
    expected = {'card_number':re.sub(r'\D','',p.stem.split('-',2)[2])} if card else truth.get(p.name,{})
    if isinstance(expected,dict) and 'fields' in expected:
        expected=expected['fields']
    actual = {key:field.get('value') for key,field in response['fields'].items()}
    row={'file':p.name,'kind':kind,'expected':expected,'fields':response['fields'],'match':bool(expected) and all(actual.get(k)==v for k,v in expected.items() if v is not None),'total_ms':round((time.perf_counter()-started)*1000,2),'processing':response['processing'],'warnings':response['warnings']}
    rows.append(row)
    print(p.name.split('-')[0:2],row['match'],row['total_ms'],flush=True)
    Path(args.output).write_text(json.dumps({'rows':rows,'summary':{k:{'samples':len(rs:=[x for x in rows if x['kind']==k]),'matches':sum(x['match'] for x in rs),'mean_ms':round(statistics.mean(x['total_ms'] for x in rs),2)} for k in {x['kind'] for x in rows}}},ensure_ascii=False,indent=2),encoding='utf-8')
