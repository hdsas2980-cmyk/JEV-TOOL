import copy
import importlib
from pathlib import Path
import pytest

@pytest.fixture
def migrate(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / 'scripts'))
    return importlib.import_module('nx_report_status_migration').transform

@pytest.fixture
def task():
    return {'source_entities': [{'name':'IO','alias':'IO'}],
            'filters':[{'kind':'comparison','value':'eq','args':[{'kind':'field','value':'IO.ReportStatus'},{'kind':'constant','value':1}]},
                       {'kind':'comparison','value':'eq','args':[{'kind':'field','value':'IO.RTID'},{'kind':'constant','value':225}]}],
            'mappings':[{'target':'unit','expression':{'kind':'field','value':'unit_directory.UnitID'}}],
            'enabled':True,'version':22,
            'target_options':{'source_contract':{'required_report_status':1,'unit_directory':{'current_field':'unit_directory.UnitID'}}}}

def test_minimal_change_idempotent(migrate,task):
    original=copy.deepcopy(task);changed=migrate(task)
    assert task==original and changed['filters'][0]['value']=='ge'
    assert changed['filters'][1:]==task['filters'][1:]
    for k in ['source_entities','mappings','enabled','version']:
        assert changed[k]==task[k]
    assert changed['target_options']['source_contract']['unit_directory']==task['target_options']['source_contract']['unit_directory']
    assert 'required_report_status' not in changed['target_options']['source_contract']
    assert migrate(changed)==changed

@pytest.mark.parametrize('status,expected',[(0,False),(1,True),(2,True),(3,True),(-1,False)])
def test_evaluator_semantics(migrate,task,status,expected):
    from jev_workspace.core.integrations.evaluation import evaluate
    from jev_workspace.core.integrations.configuration import ExpressionNode
    node=migrate(task)['filters'][0]
    assert bool(evaluate(ExpressionNode.from_dict(node),{'IO.ReportStatus':status},{})) is expected

@pytest.mark.parametrize('mutation',['or','duplicate','wrong_value','dirty'])
def test_fail_closed(migrate,task,mutation):
    if mutation=='or':task['filters']=[{'kind':'logical','value':'or','args':task['filters']}]
    elif mutation=='duplicate':task['filters'].append(copy.deepcopy(task['filters'][0]))
    elif mutation=='wrong_value':task['filters'][0]['args'][1]['value']=2
    else:task['editor_state']={'filter_dirty':True}
    with pytest.raises(ValueError):migrate(task)
