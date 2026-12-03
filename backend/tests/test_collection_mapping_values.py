"""Opt-in mapping rules preserve old publication/schema fingerprints."""
import hashlib
import json
from contextlib import closing

import pytest

from jev_workspace.collection.record_store import RecordStore
from jev_workspace.collection.target_schema import Column, TableSchema


def schema(kind='integer', **options):
    return TableSchema(table='MappedRows', columns=[Column(name='Value', source_field='value', type=kind, **options)])


def test_legacy_fingerprint_and_serialization_are_exactly_unchanged():
    old = {'table': 'MappedRows', 'columns': [{'name': 'Value', 'source_field': 'value', 'type': 'integer', 'nullable': False, 'max_length': None}]}
    value = TableSchema.model_validate(old)
    assert value.model_dump() == old
    expected = hashlib.sha256(json.dumps(old, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    assert value.fingerprint() == expected
    assert schema(conversion='coerce').fingerprint() != expected
    assert schema(default_enabled=True, default_value=7).fingerprint() != expected


@pytest.mark.parametrize('kind,value,expected', [('integer','0012',12),('integer','-12',-12),('text',42,'42'),
    ('text',False,'false'),('boolean','TRUE',1),('boolean','0',0),('boolean',1,1),('decimal','1.25','1.25000000'),
    ('timestamp','2026-12-02T08:00:00+08:00','2026-12-02T00:00:00.000000+00:00')])
def test_explicit_conversion(kind, value, expected):
    assert schema(kind, conversion='coerce').project({'value':value}) == [expected]


@pytest.mark.parametrize('kind,value', [('integer','1.1'),('integer',' 1'),('integer',1.0),('integer',True),
    ('integer',str(2**63)),('text',{}),('text',float('nan')),('boolean','yes'),('boolean',2),
    ('decimal','0.000000001'),('decimal','NaN'),('timestamp','2026-12-02'),('timestamp',1796169600)])
def test_conversion_never_guesses_or_truncates(kind,value):
    with pytest.raises(ValueError):
        schema(kind, conversion='coerce').project({'value':value})


def test_default_applies_only_missing_or_null_not_falsy_values():
    value = schema(default_enabled=True, default_value=9)
    assert value.project({}) == [9]
    assert value.project({'value':None}) == [9]
    assert value.project({'value':0}) == [0]
    text = schema('text', default_enabled=True, default_value='  default  ')
    assert text.project({}) == ['  default  ']
    assert text.project({'value':''}) == ['']
    boolean = schema('boolean', default_enabled=True, default_value=True)
    assert boolean.project({'value':False}) == [0]


def test_default_validation_happens_before_publication():
    for options in [{'default_value':4},{'default_enabled':True,'default_value':'4'},{'default_enabled':True,'default_value':None}]:
        with pytest.raises(ValueError):
            schema(**options)
    assert schema(conversion='coerce',default_enabled=True,default_value='9223372036854775807').project({}) == [2**63-1]
    assert schema(nullable=True).project({}) == [None]
    with pytest.raises(ValueError):
        schema(default_enabled=True, default_value=2**60)
    with pytest.raises(ValueError):
        schema('text',max_length=1,default_enabled=True,default_value='😀')


def test_mapping_is_persisted_and_bad_batch_never_partially_writes(tmp_path):
    value = TableSchema(table='MappedRows', columns=[{'name':'Id','source_field':'id','type':'integer'},
        {'name':'Value','source_field':'value','type':'integer','conversion':'coerce','default_enabled':True,'default_value':'7'}])
    store=RecordStore(tmp_path,{},value)
    store.initialize()
    result=store.write_rows('task',[{'id':1,'value':'12'},{'id':2}],['id'])
    assert result['inserted']==2
    with pytest.raises(ValueError):
        store.write_rows('task',[{'id':3,'value':'13'},{'id':4,'value':'bad'}],['id'])
    with closing(store.connect()) as db:
        assert db.execute('SELECT Id,Value FROM MappedRows ORDER BY Id').fetchall()==[(1,12),(2,7)]


def test_disabled_defaults_not_serialized_and_strict_values_not_coerced():
    value=schema()
    with pytest.raises(ValueError):
        value.project({'value':'1'})
    assert 'conversion' not in value.model_dump()['columns'][0]


@pytest.mark.parametrize('archived', [False, True])
def test_mapping_feature_blocks_rollback_without_capability(archived):
    from jev_workspace.releases.data_compatibility import collection_capabilities
    definition={'source':{'kind':'database.reader'},'sink':{'table_schema':schema(conversion='coerce').model_dump()}}
    state={'schema':1,'tasks':{'t':{'archived':archived,'draft':{'source':{'kind':'database.reader'}},'releases':[{'definition':definition}]}}}
    assert 'collection_mapping_defaults_v1' in collection_capabilities(json.dumps(state))
