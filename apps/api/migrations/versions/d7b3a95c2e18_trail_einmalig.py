"""One trail per person and provider, one run per trail, course and person.

Never deletes: where rows are there twice, it stops with their number before changing anything.
The models have named the uniqueness of runs for a while, so a database created from them has it already.

Revision ID: d7b3a95c2e18
Revises: c4a81f0e6b27
Create Date: 2026-12-28
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d7b3a95c2e18"
down_revision: Union[str, None] = "c4a81f0e6b27"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SPUR = "uq_trail_user_org"
EINMALIG = {
    "trail": (SPUR, ["user_id", "org_id"]),
    "trailrun": ("uq_trailrun_trail_course_user", ["trail_id", "course_id", "user_id"]),
}


def _vorhanden(tabelle: str, name: str) -> bool:
    return name in {u["name"] for u in sa.inspect(op.get_bind()).get_unique_constraints(tabelle)}


def _ueberzaehlige(tabelle: str, spalten: list[str]) -> int:
    """Rows beyond the first of each key; as for the constraint, NULL equals nothing."""
    felder = [sa.column(s) for s in spalten]
    gruppen = (
        sa.select(sa.func.count().label("anzahl")).select_from(sa.table(tabelle))
        .where(*(f.is_not(None) for f in felder)).group_by(*felder).having(sa.func.count() > 1).subquery()
    )
    return int(op.get_bind().execute(sa.select(sa.func.coalesce(sa.func.sum(gruppen.c.anzahl - 1), 0))).scalar_one())


def upgrade() -> None:
    # Both tables are counted before the first change: SQLite would keep a half-done one.
    doppelt = {tabelle: _ueberzaehlige(tabelle, spalten) for tabelle, (_, spalten) in EINMALIG.items()}
    if any(doppelt.values()):
        raise RuntimeError(
            f"Doppelt vorhanden: {doppelt['trail']} Lernspuren, {doppelt['trailrun']} Durchläufe. "
            "Nichts geändert, nichts gelöscht. Nachzählen ohne zu ändern: scripts/learning_bestand.py"
        )
    for tabelle, (name, spalten) in EINMALIG.items():
        if not _vorhanden(tabelle, name):
            with op.batch_alter_table(tabelle) as batch:  # SQLite cannot add a constraint in place
                batch.create_unique_constraint(name, spalten)


def downgrade() -> None:
    # Runs stay unique: the older models expect it as well, and it may have been there before.
    if _vorhanden("trail", SPUR):
        with op.batch_alter_table("trail") as batch:
            batch.drop_constraint(SPUR, type_="unique")
