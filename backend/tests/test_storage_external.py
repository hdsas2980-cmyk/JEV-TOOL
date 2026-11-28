from unittest.mock import Mock

import pytest

from jev_workspace.storage_dml import (
    SqlStatement,
    StorageDmlDialect,
    StorageExecutionBlocked,
    execute_plan,
)


def test_external_plan_requires_exact_approval():
    connection = Mock()
    plan = StorageDmlDialect("mssql").transaction((SqlStatement("SELECT 1"),), write=False)
    with pytest.raises(StorageExecutionBlocked):
        execute_plan(connection, plan)
    with pytest.raises(StorageExecutionBlocked):
        execute_plan(connection, plan, approved_external_engine="mysql")
    connection.cursor.assert_not_called()


def test_external_plan_executes_and_commits_with_exact_approval():
    connection = Mock()
    cursor = connection.cursor.return_value
    plan = StorageDmlDialect("mysql").transaction((SqlStatement("UPDATE x SET y=%s", (1,)),))
    assert execute_plan(connection, plan, approved_external_engine="mysql") == [None]
    assert cursor.execute.call_args_list[0].args == ("START TRANSACTION", ())
    assert cursor.execute.call_args_list[1].args == ("UPDATE x SET y=%s", (1,))
    connection.commit.assert_called_once_with()
    cursor.close.assert_called_once_with()


def test_mssql_uses_driver_transaction_without_nested_begin():
    connection = Mock()
    cursor = connection.cursor.return_value
    plan = StorageDmlDialect("mssql").transaction((SqlStatement("UPDATE x SET y=%s", (1,)),))
    execute_plan(connection, plan, approved_external_engine="mssql")
    cursor.execute.assert_called_once_with("UPDATE x SET y=%s", (1,))
    connection.commit.assert_called_once_with()
