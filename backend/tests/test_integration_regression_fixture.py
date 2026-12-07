import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
from integration_regression_fixture import changed_copy, fixture_database, row_digest, insert_row, assert_fresh_database


@pytest.mark.parametrize('name', ['YP','master','JEV_REG_bad','JEV_REG_20261207_123456; DROP DATABASE YP','JEV_REG_20261207_123456]'])
def test_fixture_rejects_nonisolated_or_sql_names(name):
    with pytest.raises(ValueError):
        fixture_database(name, 'YP')


def test_fixture_name_must_not_be_source():
    with pytest.raises(ValueError):
        fixture_database('JEV_REG_20261207_123456', 'jev_reg_20261207_123456')


def test_changes_are_explicit_and_do_not_touch_original_or_quantities():
    original = {'RecordID':1,'qty':11,'price':24,'number':'OLD'}
    copied, delta = changed_copy(original, {'RecordID':2,'number':'NEW'})
    assert original == {'RecordID':1,'qty':11,'price':24,'number':'OLD'}
    assert copied['qty']==11 and copied['price']==24
    assert delta == {'RecordID':{'before':1,'after':2},'number':{'before':'OLD','after':'NEW'}}
    with pytest.raises(ValueError):
        changed_copy(original, {'typo':1})


def test_digest_order_independent_but_content_sensitive():
    assert row_digest([{'a':1},{'a':2}]) == row_digest([{'a':2},{'a':1}])
    assert row_digest([{'a':1}]) != row_digest([{'a':2}])


class Cursor:
    def __init__(self, existing=False): self.calls=[]; self.existing=existing
    def execute(self, sql, args): self.calls.append((sql,args))
    def fetchall(self): return [{'name':'occupied'}] if self.existing else []


def test_values_parameterized_and_writes_only_fixture_db():
    c=Cursor()
    insert_row(c,'JEV_REG_20261207_123456','IO',{'toNo':"'; DROP TABLE IO --"},source_database='YP')
    assert c.calls==[('INSERT INTO [JEV_REG_20261207_123456].[dbo].[IO] ([toNo]) VALUES (%s)',("'; DROP TABLE IO --",))]


def test_existing_database_refused():
    c=Cursor(True)
    with pytest.raises(ValueError): assert_fresh_database(c,'JEV_REG_20261207_123456','YP')
    assert len(c.calls)==1 and c.calls[0][0].startswith('SELECT')
