from jev_workspace.storage_connection import (
    PortableRow,
    translate_sql,
    translate_statement,
)


def test_portable_row_supports_index_mapping_and_dict():
    row = PortableRow(("id", "name"), (3, "value"))
    assert row[0] == row["id"] == 3
    assert dict(row) == {"id": 3, "name": "value"}


def test_sql_translation_is_bounded_to_driver_differences():
    assert translate_sql("SELECT * FROM x WHERE id=?", "mysql") == "SELECT * FROM x WHERE id=%s"
    assert translate_sql("BEGIN IMMEDIATE", "mssql") == ""
    assert translate_sql("BEGIN IMMEDIATE", "mysql") == "START TRANSACTION"
    assert translate_sql("SELECT substr(name,1,?) FROM x ORDER BY id LIMIT ?", "mssql") == (
        "SELECT SUBSTRING(name,1,%s) FROM x ORDER BY id OFFSET 0 ROWS FETCH NEXT %s ROWS ONLY"
    )
    assert translate_sql("SELECT '?' AS literal, id FROM x WHERE id=?", "mysql") == (
        "SELECT '?' AS literal, id FROM x WHERE id=%s"
    )
    assert translate_statement(
        "SELECT * FROM x ORDER BY id LIMIT ? OFFSET ?", (20, 40), "mssql"
    ) == ("SELECT * FROM x ORDER BY id OFFSET %s ROWS FETCH NEXT %s ROWS ONLY", (40, 20))
