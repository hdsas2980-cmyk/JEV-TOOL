"""Read actual candidate PYZ; compare changed transport code with pinned source."""
import argparse
import json
from pathlib import Path

from PyInstaller.archive.readers import CArchiveReader

ROOT=Path(__file__).resolve().parents[3]
MODULES=('jev_workspace.collection.dingtalk_transport',
         'jev_workspace.collection.resources',
         'jev_workspace.core.integrations.dingtalk.errors')


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--candidate',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();candidate=args.candidate.resolve(strict=True)
    identity=json.loads((candidate/'BUILD-IDENTITY.json').read_text(encoding='utf-8-sig'))
    source=json.loads((candidate/'SOURCE-STATE.json').read_text(encoding='utf-8-sig'))
    assert identity['source']['source_hash']==source['source_hash']
    pyz=CArchiveReader(str(candidate/'Runtime/jev-runtime.exe')).open_embedded_archive('PYZ.pyz')
    checks=[]
    for name in MODULES:
        code=pyz.extract(name)
        path=ROOT/'backend/src'/Path(*name.split('.')).with_suffix('.py')
        compiled=compile(path.read_text(encoding='utf-8-sig'),code.co_filename,'exec',dont_inherit=True,optimize=0)
        assert code==compiled,name+' differs from compiled source'
        checks.append({'module':name,'present':name in pyz.toc,'compiled_code_matches_source':True})
    report={'candidate':identity['release_id'],'source_hash':source['source_hash'],'checks':checks,
            'collection_module_count':sum(k.startswith('jev_workspace.collection.') for k in pyz.toc),
            'scope':'read actual executable PYZ and compare code objects; no execution or platform request',
            'inventory_note':'RUNTIME-CONTENTS.collection.modules is a required subset, not the complete PYZ inventory'}
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'candidate':report['candidate'],'code_modules_matched':len(checks)}))


if __name__=='__main__':main()
