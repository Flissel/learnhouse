"""Learning: visibility per course (no row = LearnHouse's own rules) and the append-only log
of changes to visibility and course lead. Existing courses get no row.

Revision ID: c4a81f0e6b27
Revises: bbfd7dc8ca72
Create Date: 2026-12-28
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c4a81f0e6b27"
down_revision: Union[str, None] = "bbfd7dc8ca72"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())

    if "learning_kurs_sicht" not in tables:
        op.create_table(
            "learning_kurs_sicht",
            sa.Column("course_id", sa.Integer(), primary_key=True, nullable=False, autoincrement=False),
            sa.Column("sicht", sa.String(length=16), nullable=False),
            sa.Column("geaendert_von", sa.Integer(), nullable=True),
            sa.Column(
                "geaendert_am",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("CURRENT_TIMESTAMP"),
            ),
            sa.CheckConstraint("sicht IN ('alle', 'bestimmte')", name="ck_learning_kurs_sicht_sicht"),
            sa.ForeignKeyConstraint(["course_id"], ["course.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["geaendert_von"], ["user.id"], ondelete="SET NULL"),
        )

    if "learning_kurs_protokoll" not in tables:
        op.create_table(
            "learning_kurs_protokoll",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("course_id", sa.Integer(), nullable=False),
            sa.Column("art", sa.String(length=16), nullable=False),
            sa.Column("person_id", sa.Integer(), nullable=True),
            sa.Column("alt", sa.String(length=32), nullable=True),
            sa.Column("neu", sa.String(length=32), nullable=True),
            sa.Column("akteur_id", sa.Integer(), nullable=True),
            sa.Column(
                "am",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("CURRENT_TIMESTAMP"),
            ),
            sa.CheckConstraint("art IN ('sicht', 'leitung')", name="ck_learning_kurs_protokoll_art"),
        )


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "learning_kurs_protokoll" in tables:
        op.drop_table("learning_kurs_protokoll")
    if "learning_kurs_sicht" in tables:
        op.drop_table("learning_kurs_sicht")
