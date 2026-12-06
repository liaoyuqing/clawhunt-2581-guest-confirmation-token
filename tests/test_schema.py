from __future__ import annotations

from sqlalchemy import inspect

from app.models import Base


def test_migrated_schema_matches_models(db):
    inspector = inspect(db.get_bind())
    table_names = set(inspector.get_table_names())
    assert 'alembic_version' in table_names, 'schema was not built by alembic upgrade head'
    for table_name, table in Base.metadata.tables.items():
        assert table_name in table_names
        actual = {column['name'] for column in inspector.get_columns(table_name)}
        expected = {column.name for column in table.columns}
        assert actual == expected, table_name
