"""Acceptance must follow target-owned actor metadata and not guessed properties."""
from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts'))
from integration_live_verify import actor_from_view


def test_actor_uses_target_property_name():
    md={'Entrys':[{'Fields':[{'Key':'FAuditorId','PropertyName':'AuditorId'}]}]}
    assert actor_from_view(md,{'AuditorId':{'Id':16394,'Name':'Administrator'}},['FApproverId','FAuditorId'])['id']=='16394'


@pytest.mark.parametrize('md,model', [
    ({},{}),
    ({'Entrys':[{'Fields':[{'Key':'FCreatorId','PropertyName':'CreatorId'}]}]}, {'CreatorId':None}),
    ({'Entrys':[{'Fields':[{'Key':'FCreatorId','PropertyName':'CreatorId'}]}]}, {'CreatorId':{'Name':'Administrator'}}),
    ({'Entrys':[{'Fields':[{'Key':'FCreatorId','PropertyName':'CreatorId'}]}]}, {'CreatorId':{'Id':1},'creatorid':{'Id':2}}),
    ({'Entrys':[{'Fields':[{'Key':'FCreatorId','PropertyName':'CreatorId'},{'Key':'FCreatorId','PropertyName':'Other'}]}]}, {'CreatorId':{'Id':1}}),
])
def test_missing_or_ambiguous_actor_never_passes(md,model):
    with pytest.raises(ValueError):actor_from_view(md,model,['FCreatorId'])
