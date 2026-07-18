"""Create the PostgreSQL production schema.

Revision ID: 20260718_01
Revises:
Create Date: 2026-07-18
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

from app.database import _split_sql_script
from app.database_schema import POSTGRES_SCHEMA_SQL


revision: str = "20260718_01"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    connection = op.get_bind()
    for statement in _split_sql_script(POSTGRES_SCHEMA_SQL):
        connection.exec_driver_sql(statement)


def downgrade() -> None:
    raise RuntimeError("生产数据库基线不支持自动降级；请从切换前备份恢复。")
