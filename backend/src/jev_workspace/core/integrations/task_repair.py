"""Evidence-based repairs to task drafts; does not publish or dispatch.

Organization omission is removed only when the saved nonempty constant is
present in this account's live organization directory. Missing group binding
is filled only from a single observed grouping field. No business expression
(unit/tax/parent) is inferred or rewritten.
"""
from copy import deepcopy
from .target_defaults import has_target_default


def repair_observed_draft(value: dict, catalog: dict, organizations: list[dict]) -> tuple[dict,list[dict]]:
    if (catalog.get('profile_id')!=value.get('target_profile_id')
        or catalog.get('account_id')!=value.get('target_account')
        or catalog.get('code')!=value.get('target_type')
        or catalog.get('source')!='Kingdee.QueryBusinessInfo'):
        raise ValueError('修正证据与任务目标绑定不一致，未修改任务。')
    result=deepcopy(value);changes=[]
    fields={f['path'].casefold():f for f in catalog.get('fields',[]) if f.get('path')}
    org_numbers=[str(x.get('number') or '') for x in organizations]
    for row in result.get('mappings',[]):
        field=fields.get(str(row.get('target','')).casefold(),{})
        expression=row.get('expression') or {}
        if (row.get('use_target_default') and not has_target_default(field)
            and field.get('reference_form')=='ORG_Organizations'
            and field.get('available') is True
            and expression.get('kind')=='constant' and isinstance(expression.get('value'),str)
            and expression['value'] and org_numbers.count(expression['value'])==1):
            row['use_target_default']=False
            changes.append({'target':row['target'],'reason':'restore_saved_constant_verified_in_bound_organization_directory'})
        # A draft may be structurally incomplete. Only repair the operation
        # binding when target metadata supplies one unambiguous grouping key.
        if (value.get('published_version') is None
            and value.get('target_type')=='material_group'
            and row.get('target','').casefold()=='groupfieldkey'
            and expression.get('kind')=='field' and not expression.get('value')):
            if row.get('use_target_default'):
                row['use_target_default']=False
                changes.append({'target':row['target'],'reason':'remove_unproven_group_default_keep_draft_incomplete'})
            groups=catalog.get('grouping_fields') or []
            if len(groups)==1 and groups[0].get('key'):
                row['expression']={'kind':'constant','value':groups[0]['key']}
                row['use_target_default']=False
                changes.append({'target':row['target'],'reason':'single_target_observed_grouping_field_for_unpublished_draft'})
    return result,changes
