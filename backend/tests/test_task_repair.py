from copy import deepcopy
import pytest
from jev_workspace.core.integrations.task_repair import repair_observed_draft


def fixture():
    task={'target_type':'supplier','target_profile_id':'p','target_account':'a','published_version':1,
          'mappings':[{'target':'Model.FUseOrgId.FNumber','expression':{'kind':'constant','value':'100'},'use_target_default':True}]}
    catalog={'code':'supplier','profile_id':'p','account_id':'a','source':'Kingdee.QueryBusinessInfo',
             'fields':[{'path':'Model.FUseOrgId.FNumber','available':True,'reference_form':'ORG_Organizations','metadata_default':''}]}
    return task,catalog


def test_restore_only_existing_verified_constant_without_mutating_original():
    task,catalog=fixture();before=deepcopy(task)
    result,changes=repair_observed_draft(task,catalog,[{'number':'100'}])
    assert task==before
    assert not result['mappings'][0]['use_target_default']
    assert result['mappings'][0]['expression']==task['mappings'][0]['expression']
    assert len(changes)==1
    assert repair_observed_draft(result,catalog,[{'number':'100'}])[1]==[]


@pytest.mark.parametrize('organizations', [[],[{'number':'200'}],[{'number':'100'},{'number':'100'}]])
def test_unknown_or_ambiguous_organization_never_guessed(organizations):
    task,catalog=fixture()
    assert repair_observed_draft(task,catalog,organizations)==(task,[])


def test_wrong_account_evidence_rejected():
    task,catalog=fixture();catalog['account_id']='other'
    with pytest.raises(ValueError,match='绑定不一致'):repair_observed_draft(task,catalog,[])


def test_declared_default_is_left_as_user_selected():
    task,catalog=fixture();catalog['fields'][0]['metadata_default']='100'
    assert repair_observed_draft(task,catalog,[{'number':'100'}])==(task,[])


@pytest.mark.parametrize('published,groups,changed',[(None,[{'key':'FCustomGroup'}],True),(1,[{'key':'FCustomGroup'}],False),(None,[{'key':'A'},{'key':'B'}],True)])
def test_group_binding_is_generic_and_only_repairs_incomplete_draft(published,groups,changed):
    task,catalog=fixture();task.update(target_type='material_group',published_version=published)
    task['mappings']=[{'target':'GroupFieldKey','expression':{'kind':'field','value':''},'use_target_default':True}]
    catalog.update(code='material_group',grouping_fields=groups)
    result,changes=repair_observed_draft(task,catalog,[])
    assert bool(changes)==changed
    if changed:
        assert not result['mappings'][0]['use_target_default']
        assert result['mappings'][0]['expression']['value']==('FCustomGroup' if len(groups)==1 else '')
    else:assert result==task
