"""Learning: visibility per course and the log of changes to visibility and course lead."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Integer, String, text
from sqlmodel import Field, SQLModel

# The referenced tables must sit in the same metadata wherever these models are loaded.
from src.db import users as _users  # noqa: F401
from src.db.courses import courses as _courses  # noqa: F401


def jetzt() -> datetime:
    return datetime.now(timezone.utc)


class LearningKursSicht(SQLModel, table=True):
    """Who may read a published course; no row means LearnHouse's own rules, unchanged."""

    __tablename__ = "learning_kurs_sicht"
    __table_args__ = (
        CheckConstraint("sicht IN ('alle', 'bestimmte')", name="ck_learning_kurs_sicht_sicht"),
    )

    course_id: int = Field(
        sa_column=Column(
            Integer, ForeignKey("course.id", ondelete="CASCADE"), primary_key=True, autoincrement=False
        )
    )
    sicht: str = Field(sa_column=Column(String(16), nullable=False))
    geaendert_von: int | None = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("user.id", ondelete="SET NULL"), nullable=True),
    )
    geaendert_am: datetime = Field(
        default_factory=jetzt,
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")),
    )


class LearningKursProtokoll(SQLModel, table=True):
    """Append-only: who changed a course's visibility or lead, and when.

    The ids carry no foreign keys, so an entry outlives the course and the accounts it names."""

    __tablename__ = "learning_kurs_protokoll"
    __table_args__ = (
        CheckConstraint("art IN ('sicht', 'leitung')", name="ck_learning_kurs_protokoll_art"),
    )

    id: int | None = Field(default=None, primary_key=True)
    course_id: int = Field(sa_column=Column(Integer, nullable=False))
    art: str = Field(sa_column=Column(String(16), nullable=False))
    person_id: int | None = Field(default=None, sa_column=Column(Integer, nullable=True))
    alt: str | None = Field(default=None, sa_column=Column(String(32), nullable=True))
    neu: str | None = Field(default=None, sa_column=Column(String(32), nullable=True))
    akteur_id: int | None = Field(default=None, sa_column=Column(Integer, nullable=True))
    am: datetime = Field(
        default_factory=jetzt,
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")),
    )
